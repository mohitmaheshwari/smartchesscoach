"""
caption_pipeline — single source of truth for the per-move caption brain.

Built per Mohit + reviewer agreement 2026-05-25 + 2026-05-26:
  - "build a central layer that gets shared by both pwc and review"
  - "extract a single build_move_teaching_decision(...) pipeline that
     returns caption + suppression mutations + trap state mutations +
     principle firing + visual annotations + coaching metadata"
  - "shared logic is good. Shared performance profile is not
     automatically good." Benchmark before extraction confirmed full
     V5 brain runs 3.5ms p50 / 6.4ms p99 per move — well within PWC's
     400-700ms budget. No fast/full mode flag required.

CONTRACT (Mohit-locked semantic-product split, not procedural):

  MoveInputs (immutable, pure-function inputs the function receives)
  CrossMoveState (mutable state threaded across moves in a session/game)
  MoveTeachingDecision (the complete teaching product for ONE move)

  build_move_teaching_decision(inputs, state) → (decision, new_state)

Both callers — game_decryption_v5_service (batch game review) AND
live_v5_teaching (live PWC coaching) — become thin shims around this
function. Any future detector, cue rewrite, severity tweak, or
softening change goes in ONE place and reaches both surfaces.

EXTRACTION CONTRACT (behavior preservation):
  - Snapshot 'baseline_v99' captured pre-extraction (scripts/snapshot_captions.py)
  - Regen-diff post-extraction MUST be byte-identical for:
      caption, rule_name, severity, severity_practical, severity_canonical,
      principle_id_used, shape_pattern_id, caption_tier,
      caption_arrows, caption_highlight_squares, shape_pattern_targets
  - silent_count must be identical (silence is sacred per Mohit 2026-05-25)
  - pytest at the boundary (~20 canonical positions from v83-v99 fixes)
    guards against future regression

MIGRATION STATUS (2026-05-26):
  [in progress] Step 1: dataclasses + skeleton (this file)
  [pending] Step 2: extract severity-classification block, verify zero diff
  [pending] Step 3: extract caption_facts wiring (lost_defender_lead, etc.)
  [pending] Step 4: extract opp punishment / positional detection
  [pending] Step 5: extract simulate_* detectors
  [pending] Step 6: extract trap recognition
  [pending] Step 7: extract shape pattern selection
  [pending] Step 8: extract board state describer
  [pending] Step 9: extract render + promotion ladder dispatch
  [pending] Step 10: wire PWC to use this module
  [pending] Step 11: retire shared_coaching_v5.MoveSeverity +
                     realtime_coaching_feedback._classify_move_quality
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

import chess

from services.severity import (
    classify_severity,
    classify_severity_practical,
    PracticalSeverity,
)
from services.caption_facts import (
    forked_pair,
    PIECE_VALUE_CP,
    LegalMaterialLossCause,
    # VerifiedLineCause was used at the isinstance check below but never
    # imported, so every card reaching that branch died with
    #   NameError: name 'VerifiedLineCause' is not defined
    # The exception is caught upstream and logged at INFO, so the card simply
    # fell through to a generic floor with no reason and no arrows. Mohit
    # 2026-10-20 on two such cards in his own game, one of them a 952cp
    # blunder: "a calm move on a mistake, what the hell?" and "why it didn't
    # build the arrow?". Both questions had the same one-word answer.
    VerifiedLineCause,
    legal_exchange_gain,
    ReviewTeachingCause,
    build_legal_material_loss_cause,
    build_verified_line_cause,
    legally_hanging_pieces,
    static_exchange_eval,
)
from services.exact_endgame_service import (
    ExactEndgameCause,
    ExactEndgameEvidence,
    build_exact_endgame_cause,
    render_exact_endgame_cause,
)

logger = logging.getLogger(__name__)

# Locked by the 2026-09-01 Quality V2 evidence packet. This is the same
# legal-exchange floor used to measure 913 verified simple-hang causes.
REVIEW_LEGAL_LOSS_FLOOR_CP = 150

# --- cognitive_gap -> the fundamental the Socratic surface teaches -----------
# Review derived fundamental_violated from exactly two board facts, so across
# 8,405 stored Socratic cards 86% landed on the generic variant and 11 of the
# 19 variants never fired at all. Every analysed move already carries the
# analyser's own label. Of the 7,230 generic cards:
#
#   king_safety         1,546  21.4%   variants exist, never fired
#   piece_safety        1,083  15.0%   variants exist
#   missed_tactic         923  12.8%   -> calculate
#   endgame_technique     770  10.7%   NO honest variant
#   opening_knowledge     764  10.6%   variant asserts more than the gap does
#   tactical_oversight    433   6.0%   -> calculate
#   <no gap stored>     1,711  23.7%   stays generic
#
# Only the categories with a variant that says something the gap actually
# establishes are mapped. opening_knowledge is deliberately absent: the
# development variant claims "you moved a developed piece instead of bringing
# a new one out", which does not follow from "this move left known theory".
# endgame_technique, pawn_structure, piece_activity and time_pressure have no
# variant at all. A wrong name is worse than no name
# (services/concept_attribution.py).
#
# hanging_pieces is safe to propose because inject_socratic_user_facts already
# downgrades it back to None when no piece is actually hanging after the move.
GAP_TO_FUNDAMENTAL = {
    "piece_safety": "hanging_pieces",
    "missed_tactic": "calculate",
    "tactical_oversight": "calculate",
    "calculation_depth": "calculate",
    "king_safety": "king_safety",
}


# --- gates on the loose-piece ("you left X available") card -------------------
# Both numbers come from the 500-game distribution printed at the call site.
#
# LEGAL_LOSS_MIN_COST_CP: the move has to have cost something. Below 50cp the
# engine considers the move essentially free, so blaming it for giving a piece
# away contradicts the engine we are quoting. 63 of 641 cards (9.8%) sat here,
# including a recapture at cp_loss 0 and "Rxf8 ... Kxf8" narrated as a rook
# left available.
#
# This floor is deliberately FLAT rather than the rating-band inaccuracy floor
# from rating_resolver. The bands are a volume control for subtle engine
# preferences; a piece hanging for free is not subtle, and it is exactly what a
# 700-rated player most needs to hear. Using the bands here removed 170 cards,
# among them a genuine free knight at cp_loss 142 for a 988-rated player --
# the wrong axis for this card type.
LEGAL_LOSS_MIN_COST_CP = 50

# LEGAL_LOSS_GAME_OVER_CP: once one side is up ~15 pawns or the score is a mate
# sentinel, a card about a rook is noise -- the live examples were cards fired
# at evals of +9880 and -9990. 200 or 600 would have been far too aggressive:
# 223 of 641 cards (35%) are played when one side is already 600-1499 ahead,
# and losing a rook while down 700 is still a real mistake worth teaching.
LEGAL_LOSS_GAME_OVER_CP = 1500


def _position_already_decided(eval_after_cp: Optional[int]) -> bool:
    """True when the score after the move puts the game beyond material talk.

    Fails OPEN (returns False) when the eval is missing or unusable, so a card
    is never dropped for want of a number. That also covers the ~3.9% of stored
    analyses whose eval_before/eval_after are in PAWNS rather than centipawns:
    those read as tiny values, never trip this gate, and keep their card.
    """
    if not isinstance(eval_after_cp, (int, float)):
        return False
    return abs(float(eval_after_cp)) >= LEGAL_LOSS_GAME_OVER_CP

_EXACT_ENDGAME_REVIEW_ENABLED = os.environ.get(
    "EXACT_ENDGAME_REVIEW_ENABLED", "false"
).strip().lower() in {"1", "true", "yes", "on"}


# ────────────────────────────────────────────────────────────────────
# v104 (Mohit 2026-06-03) — FLOOR TEACHING PRINCIPLE INJECTION
# ────────────────────────────────────────────────────────────────────
# When R12 falls through to the bare "{played_san} is a mistake. {best} was
# better." shell (no failure_clause, no why_clause), append a transferable
# principle from data/captions/principle_bank.json. Selection is by
# (phase × severity bucket) and deterministic by FEN hash.

import json as _json_pb
import re as _re_pb
import zlib as _zlib_pb
from pathlib import Path as _Path_pb

_PRINCIPLE_BANK_PATH = (
    _Path_pb(__file__).resolve().parent.parent / "data" / "captions" / "principle_bank.json"
)
try:
    with open(_PRINCIPLE_BANK_PATH) as _fpb:
        _PRINCIPLE_BANK = _json_pb.load(_fpb).get("buckets", {})
    logger.info(f"[principle_bank] loaded {len(_PRINCIPLE_BANK)} buckets")
except Exception as _bank_exc:
    logger.warning(f"[principle_bank] load failed: {_bank_exc}")
    _PRINCIPLE_BANK = {}

_SHELL_RE = _re_pb.compile(
    r"^\S+\.?\s+is\s+an?\s+"
    r"(?P<sev>mistake|serious mistake|major blunder|inaccuracy)\.\s+"
    r"\S+\s+was\s+better\.?\s*$"
)


def _maybe_append_floor_principle(
    caption: str, full_move_number: int, mover_is_user: bool, fen_before: str,
) -> str:
    """Append a floor teaching principle when caption is the bare shell shape.

    Only fires on user moves (opp moves have their own variants).
    Returns the caption unchanged if shell doesn't match or bank is empty.
    """
    if not caption or not mover_is_user or not _PRINCIPLE_BANK:
        return caption
    m = _SHELL_RE.match(caption.strip())
    if not m:
        return caption
    sev = m.group("sev")
    sev_bucket = "blunder" if sev in ("serious mistake", "major blunder") else "mistake"
    mn = full_move_number or 1
    if mn <= 12:
        phase = "opening"
    elif mn <= 40:
        phase = "middlegame"
    else:
        phase = "endgame"
    bucket_key = f"{phase}_{sev_bucket}"
    bucket = _PRINCIPLE_BANK.get(bucket_key) or []
    if not bucket:
        return caption
    idx = _zlib_pb.crc32((fen_before or "").encode("utf-8")) % len(bucket)
    principle = bucket[idx]
    if not caption.endswith("."):
        caption = caption + "."
    return f"{caption} {principle}."




# ────────────────────────────────────────────────────────────────────
# CONTRACT DATACLASSES
# ────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class MoveInputs:
    """Everything a single move needs to be captioned. Pure inputs —
    no implicit caller state, no globals.

    Field naming mirrors what V5 service and live_v5_teaching pass
    today, so adoption is mechanical.
    """
    # ─── Position ────────────────────────────────────────────────
    fen_before: str
    played_san: str
    mover_is_user: bool
    mover_is_white: bool
    user_color: str  # "white" / "black" — what THIS user plays in this game/session
    full_move_number: int
    move_history_san: List[str]
    prev_move_san: Optional[str] = None  # last opponent move (for opening context)
    # (board before it, the student's last move and the stored line after it)
    prev_user_line: Optional[Tuple[str, List[str]]] = None

    # ─── Engine truth ────────────────────────────────────────────
    best_move_san: Optional[str] = None
    eval_before_cp: Optional[int] = None
    eval_after_cp: Optional[int] = None
    cp_loss: int = 0
    pv_after_played: List[str] = field(default_factory=list)
    pv_after_best: List[str] = field(default_factory=list)

    # ─── Opp-side context (batch review fills these; PWC may leave
    # them None when looking-ahead isn't available yet) ──────────
    opp_eval_before: Optional[int] = None
    opp_eval_after: Optional[int] = None
    opp_cp_loss: Optional[int] = None
    user_best_reply_san: Optional[str] = None
    # True when this move is the one the previous card recommended.
    move_was_our_recommendation: bool = False
    user_best_reply_san_is_forcing: bool = False

    # ─── Game metadata (for opening intro / curriculum walker) ───
    eco_code: Optional[str] = None
    opening_name: Optional[str] = None
    user_rating: Optional[int] = None
    # The analyser's own label for what went wrong on this move, one of the
    # nine cognitive_gap categories. Stored on every analysed move and, until
    # now, never read by the coaching layer -- which is why 86% of Socratic
    # cards fell to the generic variant. See GAP_TO_FUNDAMENTAL below.
    cognitive_gap: Optional[str] = None

    # ─── Pre-extracted optional engine candidates (V5 service fetches
    # these; PWC can skip) ───────────────────────────────────────
    engine_candidates: Optional[List[Dict[str, Any]]] = None

    # ─── State-threading needed by select_shape_pattern_record for
    # zero-diff parity with V5 inline. V5 calls A6 with prev_move
    # (chess.Move) + eval_data["best_move_uci"]; the central layer
    # uses these for context-aware shape detection + engine verifier.
    # PWC leaves as None.
    prev_move_uci: Optional[str] = None
    best_move_uci: Optional[str] = None

    # ─── PWC coach-move narration context (2026-05-26 migration off
    # smart_coaching.py per [[one-source-of-truth-for-coaching]]).
    # Set ONLY by routes/coach_play.py when the engine plays a move
    # and we want the central layer to produce the structured PWC
    # `coach_move_coaching` payload. None for V5 review and for PWC
    # user-side moves — those don't need coach-narration semantics.
    #
    # Expected shape (mirrors what shared_coaching_v5.generate_coach_
    # move_explanation reads today):
    #   {
    #     "v2": True,                            # gate flag
    #     "teaching_goal": "hanging_piece_punishment" | "fork_opportunity"
    #                    | "threat_awareness" | "opening_guidance",
    #     "why_instructive": str,                # short reason string
    #     "v2_breakdown": {"sub_scores": {...}}, # detailed v2 metric
    #     "v2_label": str,                       # short label for UI
    #   }
    coach_move_context: Optional[Dict[str, Any]] = None

    # ─── PWC user-mistake Socratic context (2026-05-27 migration off
    # smart_coaching.generate_smart_user_feedback per
    # [[one-source-of-truth-for-coaching]]). Set ONLY by
    # routes/coach_play.py:2713 when the USER played a move and
    # we want the central layer to produce the structured PWC
    # `socratic_question` / `socratic_hint` / `narrative` /
    # `focus_plan` payload that drives the post-mistake coaching panel.
    # None for V5 review, PWC coach moves, and PWC user moves that
    # aren't mistakes — those don't need Socratic semantics.
    #
    # Expected shape (mirrors generate_smart_user_feedback's inputs):
    #   {
    #     "severity": "mistake" | "blunder",  # gate flag
    #     "fundamental_violated": str | None,  # hanging_pieces, ...
    #     "coach_intent": str | None,          # hanging_piece_punishment,...
    #     "phase": "opening" | "middlegame" | "endgame",
    #   }
    socratic_context: Optional[Dict[str, Any]] = None
    # Offline corpus audits replay stored Stockfish evidence and must never
    # initialize a fresh engine verifier. Runtime callers retain the deployed
    # behavior unless they explicitly opt out.
    allow_fresh_engine_verification: bool = True

    # ─── Coach Conductor: the player-model digest (docs/pwc_coach_conductor_scope.md).
    # The output of coach_conductor.player_motif_threads() — which motifs are THIS
    # player's recurring story (defense walk-into / offense slipping). When present
    # and the move is an engine-confirmed instance of one of them, the door surfaces
    # a personalized STATEMENT thread as the caption (the conductor's chosen "one most
    # useful thing"). None for review without a player model and for coach moves.
    player_motif_threads: Optional[Dict[str, Any]] = None

    # ─── Coach Conductor: the player's recurring OPENING mistakes
    # (coach_conductor.player_opening_threads() — {family: {played_san: ...}}).
    # Engine-confirmed recurring deviations only (sound deviations are filtered
    # out upstream). When the move is the player's recurring first-deviation in a
    # recognized opening AND costs real eval, the door PREPENDS an "again"
    # recurrence framing to the caption. None for review / coach moves.
    player_opening_threads: Optional[Dict[str, Any]] = None

    # ─── Coach Conductor: the player's CONCEPT strengths + weaknesses from
    # user_concept_understanding. See docs/pwc_memory_wiring_scope.md §5 Item B,
    # shipped 2026-07-08. Shape: {weaknesses: {cid: {name, clean_rate_pct, ...}},
    # strengths: {cid: ...}}. When the played move's principle_id_used matches a
    # weakness concept AND severity is mistake+, the door fires a STATEMENT
    # thread: "There it is again — [concept name]. This is the pattern you've
    # been slipping on. Slow down here." Silent on strengths (mastered concepts
    # never nagged). None for review / coach moves.
    player_concept_threads: Optional[Dict[str, Any]] = None

    # ─── Coach Conductor: user's STRONG openings (2026-07-08, Item E).
    # Set of normalized opening names (from services.player_performance.
    # get_strong_openings — ≥5 games, ≥55% win rate). When the player is
    # currently in one of these AND plays a sound move, fires a strength
    # thread: "You own the {opening} — this is your weapon. Trust it."
    # Complements player_opening_threads (which is the MISTAKE side).
    strong_openings: Optional[Set[str]] = None

    # ─── Coach Conductor: identity engine narrative (Item C).
    # {level, main_leak_label, phase_label, style_label} from
    # coach_conductor.player_identity_lead_in — high-confidence only.
    # When any conductor thread fires, decorated with a short
    # identity-cued lead-in ONCE per session. Silent for medium/low
    # confidence, and never for coach moves.
    player_identity: Optional[Dict[str, Any]] = None

    # ─── Session focus — the ACTIVE GOAL FILTER (Phase 1, 2026-07-08).
    # Mohit push: "if it's goal, coach should act on it." This is the
    # focus_bridge output at session start ({topic_key, topic_label,
    # dominant_subtype, days_into_focus, ...}). When a conductor thread
    # fires with a kind that aligns with the focus topic, the door
    # decorates the thread with a short "that's your [topic] focus this
    # week" anchor — so the coach voice EXPLICITLY connects today's stated
    # goal to what it just said. Once per session (goal_anchor restraint).
    session_focus: Optional[Dict[str, Any]] = None

    # Batch Review loads the real player context in shadow before rollout.
    # The decision still records the structured connection, but visible text
    # stays byte-for-byte on the base caption until the Stage 4 flag is on.
    # Live PWC leaves this False to preserve its existing conductor rollout.
    player_context_shadow_only: bool = False

    # Optional evidence packets are produced by their owning services. The
    # caption pipeline validates and consumes them; it never invokes a model
    # or tablebase subprocess itself.
    exact_endgame_evidence: Optional[Dict[str, Any]] = None
    human_policy_evidence: Optional[Dict[str, Any]] = None
    # Immutable background evidence for the played and candidate branches.
    # The central pipeline validates its source fingerprint before use.
    candidate_caption_evidence: Optional[Dict[str, Any]] = None
    # Every move the game played after this one, when the whole game is known
    # (a finished game's review). None while a game is being played. Read only
    # to say what the game did after a trap's bait was taken.
    game_san_after: Optional[List[str]] = None


@dataclass
class CrossMoveState:
    """Mutable state threaded across moves in a session OR game.

    Batch-review callers (V5 service) build a fresh state per game and
    discard at end. Live callers (PWC) persist this to coach_sessions
    Mongo doc and reload it on each move.

    Field names align with current persistence:
      - v5_fired_principles  ↔ coach_sessions.v5_fired_principles
      - v5_fired_state_keys  ↔ coach_sessions.v5_fired_state_keys
      - v5_trap_state        ↔ coach_sessions.v5_trap_state  (NEW)
      - v5_prev_user_eval_after ↔ coach_sessions.v5_prev_user_eval_after  (NEW)
    """
    fired_principles: Set[str] = field(default_factory=set)
    fired_state_keys: Set[Tuple] = field(default_factory=set)
    # Trap recognition state (V5 service tracks this game-wide; PWC
    # GAINS this when we wire the shared pipeline).
    active_trap: Optional[Dict[str, Any]] = None
    active_trap_step_cursor: int = 0
    active_trap_setup_completed_by_user: bool = False
    # Previous user eval_after — needed for opp cp_loss computation
    # on the NEXT opp move. Game-wide for batch; session-wide for PWC.
    prev_user_eval_after: Optional[int] = None

    # What the PREVIOUS card told the player to play. Read on the next user
    # move so a generic lesson cannot scold the very move we prescribed.
    last_recommended_san: Optional[str] = None
    # Coach Conductor restraint: motif-thread keys already pulled this game
    # ("offense:skewer", "defense:fork"). A thread fires at most once per game.
    # Mutated in place by the door when a thread fires; the caller persists it.
    conductor_threads_pulled: Set[str] = field(default_factory=set)


@dataclass
class StateMutations:
    """What changed in CrossMoveState during this move. Callers apply
    these atomically (PWC) or thread into next iteration (V5 service).

    Returning mutations explicitly (vs. mutating state in place) lets
    callers decide WHEN to persist: PWC writes only at end-of-success
    so an exception mid-move doesn't corrupt session state.
    """
    fired_principles_added: Set[str] = field(default_factory=set)
    fired_state_keys_added: Set[Tuple] = field(default_factory=set)
    active_trap_after: Optional[Dict[str, Any]] = None  # None = no change OR cleared
    active_trap_cleared: bool = False  # explicit clear signal
    active_trap_step_cursor_after: int = 0
    active_trap_setup_completed_by_user_after: bool = False
    prev_user_eval_after: Optional[int] = None
    # Carries the recommendation this card makes to the next move.
    last_recommended_san_after: Optional[str] = None
    # Coach Conductor: motif-thread key(s) pulled this move ("offense:skewer").
    # Caller unions into the session's conductor_threads_pulled for restraint.
    conductor_threads_pulled_added: Set[str] = field(default_factory=set)


@dataclass
class TextSurface:
    """The user-visible caption text."""
    caption: str = ""
    rule_name: str = "R_FALLBACK"


@dataclass
class VisualSurface:
    """User-visible visual annotations."""
    arrows: List[Dict[str, str]] = field(default_factory=list)
    highlight_squares: List[str] = field(default_factory=list)
    # The picture for the move we RECOMMEND, which lives on a different board:
    # board_before + the best move, not the board the card renders. Kept apart
    # from `arrows` so it can never be drawn over the played position -- that
    # is the whole bug this field exists to avoid. The review page shows it on
    # "What if I played X?", which already puts that exact position on screen.
    best_move_arrows: List[Dict[str, str]] = field(default_factory=list)
    best_move_arrows_fen: str = ""
    # The words an OPPONENT card's arrows were chosen for. The review service
    # rewrites the text afterwards (stored caption, verify-soften), and
    # compares against this to pick the arrows again for the words it ships.
    arrows_chosen_for: Optional[str] = None


@dataclass
class TeachingMeta:
    """Categorical metadata about WHAT was taught and HOW severe."""
    severity: str = "context"  # user-facing tier ("good"/"mistake"/"opp_mistake"/...)
    severity_canonical: str = "good"
    severity_practical: str = "good"
    caption_tier: str = "NONE"  # HIGH / MID / LOW / NONE per caption_classifier
    # Mohit 2026-05-31: the actual severity WORD R12 chose for the
    # rendered caption text (e.g. "is a mistake" -> "mistake"). Differs
    # from `severity` (which is the cp_loss-based canonical) when R12
    # tier resolution applies bumps/falls (played_smaller_win,
    # canonical-mistake-stayed-balanced, etc.). Frontend badge derives
    # from this field so the board badge and caption text always agree.
    # None when the caption isn't an R12-severity caption (clean move,
    # R15 good-move, opening intro, silent).
    caption_severity_word: Optional[str] = None
    # WHAT this card explained about the move the player actually made, or
    # None when it only named a better move. The name of the clause, so the
    # answer is countable rather than guessable.
    #
    # Added 2026-10-21 because nobody could measure it. `failure_clause` is
    # set on a LOCAL dict inside caption_templates.render and never reaches
    # the card, so the only way to ask "does this explain the played move?"
    # was to keyword-match the prose -- which I did twice, in two different
    # ways, and got wrong both times: a keyword pass scored
    # "Bxf7+ leaves your bishop undefended" and "Qd2 loses to Qxf2+" as cards
    # that explain nothing. Caption quality that cannot be counted can only be
    # found by Mohit reading cards, which is how it has been found so far.
    explains_played: Optional[str] = None
    has_teaching_content: bool = False
    principle_id_used: Optional[str] = None
    principle_cue: str = ""
    shape_pattern_id: Optional[str] = None
    shape_pattern_name: Optional[str] = None
    shape_pattern_desc: Optional[str] = None
    shape_pattern_targets: List[str] = field(default_factory=list)
    shape_pattern_mover: Optional[str] = None
    shape_pattern_executing_move: Optional[str] = None
    # Decisiveness / win-prob fields surface on the move record for
    # downstream consumers (admin/captions UI, future home-intelligence).
    mover_winprob_before: float = 0.5
    mover_winprob_after: float = 0.5
    mover_winprob_delta: float = 0.0
    mover_state_before: str = "balanced"
    mover_state_after: str = "balanced"
    stayed_winning: bool = False
    decisiveness_changed: bool = False


@dataclass
class CoachExtras:
    """Structured multi-field payload the PWC `coach_move_coaching`
    surface consumes. Frontend `CoachPlay.jsx:1344-1462` reads these.

    Populated ONLY when MoveInputs.coach_move_context is set (i.e., this
    move is the engine's move in a PWC live session and the caller asked
    for coach-narration). For all other contexts (V5 review, PWC user
    side) this stays None on the MoveTeachingDecision and the caller
    ignores it.

    Architectural note (2026-05-26): this dataclass exists so the
    central layer can produce the same rich shape that smart_coaching.py
    produces today, WITHOUT the LLM hallucination risk. Per
    [[one-source-of-truth-for-coaching]] the goal is to delete
    smart_coaching.py entirely once this path is wired and verified.

    Field semantics mirror smart_coaching.py / shared_coaching_v5.
    generate_coach_move_explanation return shape:
      - explanation: primary caption ("Nxe5 captures the undefended pawn.")
      - plan: what the user should think about next ("Always check ...")
      - threats: specific concrete threats the move creates
      - teaching_point: universal principle reinforcement
      - hint_for_user: actionable Socratic question for the user
      - opponent_opportunity: when the coach's move left something the
        student can exploit, describe it; else None.
      - v2_intent / v2_label: pass-through from coach_move_context for
        the UI badge.
    """
    move_san: str = ""
    explanation: str = ""
    plan: str = ""
    threats: List[str] = field(default_factory=list)
    teaching_point: str = ""
    hint_for_user: str = ""
    opponent_opportunity: Optional[Dict[str, Any]] = None
    v2_intent: Optional[str] = None
    v2_label: Optional[str] = None


@dataclass
class SocraticExtras:
    """Structured multi-field payload for PWC user-mistake coaching.
    Mirrors the dict shape that smart_coaching.generate_smart_user_
    feedback returns today (consumed by routes/coach_play.py:2734-
    2762 as socratic_question / socratic_hint / narrative / focus_plan).

    Populated ONLY when MoveInputs.socratic_context is set AND the
    R18_socratic_user_mistake.json suppression gates don't fire
    (cp_loss<80, user-addresses-threat, known opening theory). When
    populated, frontend renders the post-mistake coaching panel.

    Architectural note (2026-05-27): this exists so the central layer
    can produce the user-mistake Socratic shape deterministically,
    matching the migration pattern of CoachExtras (PR-1 through PR-5,
    commits c226d142 → abbd7f88). Per [[one-source-of-truth-for-
    coaching]] the goal is to delete smart_coaching.py entirely once
    this path is wired and verified.

    Field semantics:
      - narrative: 1-2 sentences naming what went wrong + habit to build
      - plan: what to focus on for the next 2-3 moves (drives the UI's
              "active coach plan" persistence in coach_sessions)
      - question: one Socratic question (< 20 words)
      - hint: one-sentence hint when the student can't answer
    """
    narrative: str = ""
    plan: str = ""
    question: str = ""
    hint: str = ""


@dataclass
class CaptionExplanation:
    """Structured, auditable meaning behind the rendered coach sentence.

    The UI may render the strings, but it must never infer these fields by
    parsing prose.  `player_connection` is populated only when an existing
    evidence-backed conductor thread fired on this exact position.
    """
    board_explanation: str = ""
    player_connection: str = ""
    transferable_instruction: str = ""
    confidence: str = "silent"  # verified | limited | silent
    provenance: List[str] = field(default_factory=list)
    personal_evidence: Optional[Dict[str, Any]] = None
    final_verified: bool = False
    rendered_personalization: bool = False
    rollout_mode: str = "shadow"  # shadow | visible


@dataclass(frozen=True)
class CandidateComparison:
    """One compact, replayable comparison from verified branch evidence."""
    headline: str
    played_summary: str
    stronger_summary: str
    memory_cue: str
    played_line_moves: Tuple[str, ...]
    stronger_line_moves: Tuple[str, ...]
    source_fingerprint: str
    evidence_fingerprint: str
    cause_fingerprint: str
    proof_authority: str
    proof_version: str
    schema_version: str = "candidate_comparison.v1"

    def __post_init__(self) -> None:
        required = (
            self.headline, self.played_summary, self.stronger_summary,
            self.memory_cue, self.source_fingerprint, self.evidence_fingerprint,
            self.cause_fingerprint,
            self.proof_authority, self.proof_version,
        )
        if any(not str(value).strip() for value in required):
            raise ValueError("candidate comparison fields must be non-empty")
        if len((self.played_summary + " " + self.stronger_summary).split()) > 32:
            raise ValueError("candidate comparison exceeds the 32-word reading lock")
        if len(self.memory_cue.split()) > 18:
            raise ValueError("candidate memory cue exceeds the 18-word reading lock")
        if not self.played_line_moves or not self.stronger_line_moves:
            raise ValueError("candidate comparison requires two replayable branches")

    def public_dict(self) -> Dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "headline": self.headline,
            "played": {"summary": self.played_summary, "moves": list(self.played_line_moves)},
            "stronger": {"summary": self.stronger_summary, "moves": list(self.stronger_line_moves)},
            "memory_cue": self.memory_cue,
            "source_fingerprint": self.source_fingerprint,
            "evidence_fingerprint": self.evidence_fingerprint,
            "cause_fingerprint": self.cause_fingerprint,
            "proof": {"authority": self.proof_authority, "version": self.proof_version},
        }


@dataclass
class MoveTeachingDecision:
    """The complete teaching product for one move.

    Caller responsibilities:
      - Persist `text` + `visual` to the move record / coach_messages
      - Apply `state_mutations` to CrossMoveState (atomically for PWC)
      - Use `teaching_meta` for downstream consumers (UI, audit, classifier)
      - Pass `debug_facts` to admin UI / authoring tools (do NOT use for
        rendering — it's the post-extract facts dict for inspection only)
      - When `coach_extras` is populated, persist it as the PWC
        `coach_move_coaching` payload (frontend `CoachPlay.jsx`).
    """
    text: TextSurface = field(default_factory=TextSurface)
    visual: VisualSurface = field(default_factory=VisualSurface)
    teaching_meta: TeachingMeta = field(default_factory=TeachingMeta)
    state_mutations: StateMutations = field(default_factory=StateMutations)
    # The full caption_facts dict — for debug / audit / authoring UI
    # only. Renderers SHOULD NOT read this; they consume the typed
    # fields above. (Per reviewer's "no downstream renderer consumes
    # cosmetic shifts" rule.)
    debug_facts: Dict[str, Any] = field(default_factory=dict)
    # Trap record from A5's update_trap_recognition_state. None when
    # no setup completed and no continuation step matched. Caller
    # writes this to move record for downstream consumers (R_PROMOTED_
    # trap_setup, frontend "Play this line" UI).
    trap_record: Optional[Dict[str, Any]] = None
    # Shape pattern record from A6's select_shape_pattern_record.
    # None when neither pre-move nor post-move shape detection fired.
    # Caller writes pattern_id / pattern_name / pattern_desc / mover /
    # targets / executing_move to move record.
    shape_pattern_record: Optional[Dict[str, Any]] = None
    # Whether the caller should suppress the entire teaching surface
    # (e.g. forced recapture, book move, suppressed by session-level
    # gates). Caller decides what to do — usually skip writing to UI.
    should_skip: bool = False
    skip_reason: str = ""
    # PWC coach-move narration payload (2026-05-26 migration). Populated
    # ONLY when MoveInputs.coach_move_context is set; None otherwise.
    # See CoachExtras docstring for field semantics.
    coach_extras: Optional[CoachExtras] = None
    # Explicit SAN sequence for the existing Game Review "Play this line"
    # interaction. Opponent-side alternatives cannot reuse pv_after_best from
    # the played-move record, so A3 returns the legally reconstructed line and
    # the central decision must carry it across the V5 boundary.
    coach_line_moves: List[str] = field(default_factory=list)
    coach_line_length_hint: Optional[int] = None
    # PWC user-mistake Socratic payload (2026-05-27 migration). Populated
    # ONLY when MoveInputs.socratic_context is set AND the R18 gates
    # don't suppress (cp_loss<80, threat-handling, opening theory).
    # See SocraticExtras docstring for field semantics.
    socratic_extras: Optional[SocraticExtras] = None
    # Stage 4: typed causal/personal explanation.  Both Review and PWC
    # receive the same shape; callers no longer need to parse caption prose.
    explanation: CaptionExplanation = field(default_factory=CaptionExplanation)
    # Canonical, typed position cause. Downstream surfaces may project this
    # value but must not rebuild it from prose or rerun chess inference.
    cause: Optional[ReviewTeachingCause] = None
    # Coach Conductor: the player-model thread that fired this move, if any.
    # Personal context frames the verified chess explanation; under the Stage
    # 4 renderer it never replaces that explanation.
    # Shape: {"kind","motif","side","text"}. None when no thread fired.
    conductor_thread: Optional[Dict[str, Any]] = None
    # Auditable derived evidence. Neither field is parsed from prose.
    exact_endgame_evidence: Optional[Dict[str, Any]] = None
    human_policy_evidence: Optional[Dict[str, Any]] = None
    # Surface-neutral, typed explanation questions for an exact submitted
    # move. Callers render the contract; they never rebuild chess facts.
    reason_bundle: Optional["TeachingReasonBundle"] = None
    candidate_comparison: Optional[CandidateComparison] = None


def build_reason_bundle_for_move(
    *,
    fen_before: str,
    submitted_move: str,
    quality_id: str,
):
    """Dispatch exact reason construction through promoted fact providers."""
    from services.destination_safety_detector import (
        QUALITY_ID as DESTINATION_SAFETY_QUALITY_ID,
        build_destination_safety_reason_bundle,
    )

    if quality_id == DESTINATION_SAFETY_QUALITY_ID:
        return build_destination_safety_reason_bundle(fen_before, submitted_move)
    return None


def build_candidate_comparison(
    inputs: MoveInputs,
    cause: Optional[ReviewTeachingCause],
) -> Optional[CandidateComparison]:
    """Compose one short comparison from a currently authorized exact cause."""
    if cause is None or not inputs.candidate_caption_evidence:
        return None
    from services.candidate_caption_evidence import CandidateEvidence, root_moves
    from services.detector_quality import QualitySurface, is_authorized

    quality_id = (
        "review:exact_endgame_result_change"
        if isinstance(cause, ExactEndgameCause)
        else "review:verified_single_game_cause"
    )
    if not is_authorized(quality_id, QualitySurface.CAPTION):
        return None
    source_row = {
        "fen_before": inputs.fen_before,
        "move_san": inputs.played_san,
        "best_move_san": inputs.best_move_san,
        "best_move_uci": inputs.best_move_uci,
        "eval_before": inputs.eval_before_cp,
        "eval_after": inputs.eval_after_cp,
        "cp_loss": inputs.cp_loss,
        "pv_after_played": list(inputs.pv_after_played or ()),
        "pv_after_best": list(inputs.pv_after_best or ()),
        "is_opponent_move": not inputs.mover_is_user,
        "move_number": inputs.full_move_number,
    }
    try:
        evidence = CandidateEvidence.from_document(
            inputs.candidate_caption_evidence, source_row
        )
        _board, played, best = root_moves(source_row)
        played_branch = evidence.branch(played.uci())
        best_branch = evidence.branch(best.uci())
        if played_branch is None or best_branch is None:
            return None
    except (TypeError, ValueError):
        return None

    if isinstance(cause, LegalMaterialLossCause):
        affected = cause.affected.piece
        if cause.played_capture is not None:
            headline = "Count both sides of the trade"
            played_summary = (
                f"{inputs.played_san} takes their {cause.played_capture.piece}, "
                f"but {cause.punishment_san} takes your {affected}."
            )
        else:
            headline = f"Your {affected} needed protection"
            played_summary = (
                f"{inputs.played_san} leaves your {affected} on "
                f"{cause.affected.square} open to {cause.punishment_san}."
            )
        # A purpose is proven for the engine's move, so it names that move;
        # pairing it with the avoidable move printed "Bxe6 moves it away".
        stronger = (
            cause.best_move_san
            if cause.best_move_purpose
            else cause.avoidable_with_san or cause.best_move_san
        )
        purpose = {
            "moves_affected_piece": f"{stronger} moves it away.",
            "removes_attacker": f"{stronger} removes the attacker.",
            "adds_defender": f"{stronger} adds enough protection.",
        }.get(cause.best_move_purpose, f"{stronger} keeps that piece safe.")
        return CandidateComparison(
            headline=headline,
            played_summary=played_summary,
            stronger_summary=purpose,
            memory_cue="Count what you take and what comes back before starting a capture.",
            played_line_moves=played_branch.moves_san,
            stronger_line_moves=best_branch.moves_san,
            source_fingerprint=evidence.source_fingerprint,
            evidence_fingerprint=evidence.document()["fingerprint"],
            cause_fingerprint=cause.fingerprint,
            proof_authority=cause.proof_authority,
            proof_version=cause.proof_version,
        )

    if isinstance(cause, VerifiedLineCause):
        if cause.lesson_kind == "missed_forced_mate":
            headline = "A checkmating finish was available"
            played_text = f"{inputs.played_san} lets the finish pass."
            stronger_text = f"{cause.best_move_san} starts a line that ends in checkmate."
            memory = "Check every forcing reply before leaving an attack."
        elif cause.lesson_kind == "allowed_forced_mate":
            headline = "This move opened the door to mate"
            played_text = f"{inputs.played_san} allows {cause.reply_san} and a forced checkmate."
            stronger_text = f"{cause.best_move_san} stops that finish."
            memory = "Before moving, scan every check your opponent gets next."
        elif cause.lesson_kind == "exchange_sequence":
            headline = "The capture sequence ends badly"
            played_text = f"{inputs.played_san} starts a sequence that leaves you down material."
            stronger_text = f"{cause.best_move_san} avoids that exchange."
            memory = "Count every recapture before beginning a trade."
        elif cause.lesson_kind == "missed_material_opportunity" and cause.first_best_capture:
            target = cause.first_best_capture
            headline = "A material win was hiding here"
            played_text = f"{inputs.played_san} misses the {target.captured_piece} on {target.captured_square}."
            stronger_text = f"{cause.best_move_san} begins the line that wins it."
            memory = "Follow each candidate until you see what it actually wins."
        else:
            return None
        return CandidateComparison(
            headline=headline,
            played_summary=played_text,
            stronger_summary=stronger_text,
            memory_cue=memory,
            played_line_moves=played_branch.moves_san,
            stronger_line_moves=best_branch.moves_san,
            source_fingerprint=evidence.source_fingerprint,
            evidence_fingerprint=evidence.document()["fingerprint"],
            cause_fingerprint=cause.fingerprint,
            proof_authority="caption_facts.build_verified_line_cause",
            proof_version=cause.proof_version,
        )
    return None


# ────────────────────────────────────────────────────────────────────
# EXTRACTED PIPELINE HELPERS
# ────────────────────────────────────────────────────────────────────
#
# Each helper is a self-contained extraction of a block that used to
# live inline in game_decryption_v5_service.py per-move loop. V5
# service calls them as it migrates; PWC's live_v5_teaching will call
# them too once the migration completes.
#
# CONTRACT: each helper MUST be a pure function (same inputs → same
# outputs, no globals, no side effects). The snapshot diff against
# baseline_v99.json proves zero behavioural drift on extraction.


@dataclass(frozen=True)
class SeverityComputation:
    """Output of compute_severity_for_move(). Bundles canonical +
    practical classification + forced-recapture detection so V5
    service / PWC can consume them with one call instead of the
    ~80 lines of inline orchestration that used to live in V5 service.

    NOTE: book-move downgrade and best-equals-played sanity downgrade
    are NOT yet inside this helper — V5 service still applies them
    inline. They'll move in a follow-up extraction once we're confident
    they're safe to share with PWC (PWC currently has no notion of
    book moves; folding it in is an additive capability gain there).
    """
    severity_user_facing: str        # "good" / "inaccuracy" / "opp_mistake" / ...
    severity_canonical: str          # raw cp_loss-based tier
    practical: PracticalSeverity
    is_forced_recapture: bool
    # v159 (2026-09-15): set when the played move IS the engine's top
    # choice, so no caller fault-frames it. The old downgrade lived
    # inline in V5 service gated on `is_user`, so opponent moves were
    # never covered ("Opponent's Nxh4 is an inaccuracy" on a move the
    # engine itself plays). Measured on the 426 user-flagged moves
    # carrying FEN+caption: 67 were the engine's own top move at depth
    # 16, ~15 of them captioned as a fault.
    is_best_equals_played: bool = False
    # Set when the played move delivers checkmate. Mate dominates every
    # positional read: Qf8# was captioned "Weak Squares - their bishop is
    # the wrong colour..." and b8=Q# "Free Pawn - push it to promote",
    # both on the move that ended the game.
    played_is_mate: bool = False
    # v186 (2026-10-05): the mover had a forced mate before this move and
    # still has one after it. Such a move is never an error tier, however
    # large cp_loss looks -- in a mate position cp_loss is the gap between
    # two clamped mate scores, so a slower mate reads like lost material.
    # 7,714 corpus moves preserve a mate; 94 were tiered as errors and 90
    # of those had the mate get FASTER.
    mate_preserved: bool = False



def is_quiet_opening_king_walk(
    board_before: Optional[chess.Board],
    played_move: Optional[chess.Move],
    full_move_number: Optional[int],
    max_full_move: int = 10,
) -> bool:
    """A king step in the opening that throws away castling for nothing.

    Mohit 2026-09-28, on a card badged GOOD with a green tick: "coach
    shouldn't really appreciate this, king out in the open in the second or
    third move you know, this should be criticised." The move was 2...Kf7,
    cp_loss 71 -- four points under the 75 the rating band needs to call
    anything an inaccuracy, because the position was already poor after
    1...f6 so the engine saw little ADDITIONAL loss. Centipawns measure the
    position; they do not measure having given up castling on move two.

    Deliberately narrow, because the first version was not. Over 600 games,
    38 early king moves forfeit castling -- and 25 of them have cp_loss 0
    because they are RECAPTURES: Kxe2, Kxf7, Kxd8, usually forced and
    perfectly correct. Criticising those would be worse than the bug.

    So: not a capture, not escaping check, and it must actually destroy
    castling rights the player still had. That leaves 5 in 600 games, and
    all five already score 108cp or worse -- so this floor changes almost
    nothing except the case where the engine happens to shrug.
    """
    if board_before is None or played_move is None:
        return False
    if full_move_number is not None and full_move_number > max_full_move:
        return False
    try:
        piece = board_before.piece_at(played_move.from_square)
        if piece is None or piece.piece_type != chess.KING:
            return False
        if board_before.is_capture(played_move):
            return False          # a recapture is usually forced, and fine
        if board_before.is_check():
            return False          # moving out of check is not a choice
        if board_before.is_castling(played_move):
            return False          # castling IS the thing we want
        colour = piece.color
        had_rights = (board_before.has_kingside_castling_rights(colour)
                      or board_before.has_queenside_castling_rights(colour))
        if not had_rights:
            return False
        after = board_before.copy(stack=False)
        after.push(played_move)
        keeps = (after.has_kingside_castling_rights(colour)
                 or after.has_queenside_castling_rights(colour))
        return not keeps
    except Exception:
        return False


def compute_severity_for_move(
    *,
    cp_loss: int,
    opp_cp_loss: int,
    is_user: bool,
    is_white: bool,
    user_color: str,
    # For canonical mate-sentinel escape hatch (always user POV, signed)
    mate_sentinel_eval_cp: Optional[int],
    mate_sentinel_eval_before_cp: Optional[int] = None,
    # For practical severity. classify_severity_practical sign-flips
    # internally based on mover_is_white, so these MUST be white-POV
    # (the raw eval_data values). For user moves V5 service reads
    # eval_data["eval_before"] / ["eval_after"] (white POV); for opp
    # moves V5 tracks them separately as opp_eval_before/after.
    user_eval_before_white_pov: Optional[int],
    user_eval_after_white_pov: Optional[int],
    opp_eval_before: Optional[int],
    opp_eval_after: Optional[int],
    board_before: chess.Board,
    played_move: Optional[chess.Move],
    prev_move: Optional[chess.Move],
    # v159: engine truth for the best-equals-played sanity downgrade.
    # Both optional - when either is missing the downgrade is skipped
    # (right-or-silent; we never guess that a move was best).
    # Needed by the opening king-walk floor. A real parameter, not a name
    # borrowed from a caller's scope: doing that an hour earlier threw a
    # NameError that a bare `except` swallowed, taking a whole caption block
    # with it silently.
    full_move_number: Optional[int] = None,
    best_move_san: Optional[str] = None,
    played_san: Optional[str] = None,
) -> SeverityComputation:
    """Replicates game_decryption_v5_service.py lines 2988-3082 (severity
    classification + practical-severity + forced-recapture detection),
    EXCLUDING the book-move and best-equals-played sanity downgrades
    which stay in V5 service for this extraction.

    Args (all explicit — no implicit caller state):
      cp_loss / opp_cp_loss        : centipawn loss for user / opp move
      is_user                      : True if user played this move
      is_white                     : True if the mover is white
      user_color                   : "white" / "black" — the user's colour
      mate_sentinel_eval_cp        : engine eval AFTER move, USER POV
                                     (signed). Used only for canonical
                                     classifier's mate-walked-into
                                     escape hatch.
      mate_sentinel_eval_before_cp : engine eval BEFORE move, USER POV
                                     (signed). Lets that hatch tell a move
                                     that walked into a mate from one made
                                     while already being mated, which the
                                     post-move eval alone cannot.
      user_eval_before_white_pov   : white-POV engine eval BEFORE this
                                     move (used for practical-severity
                                     when is_user=True).
      user_eval_after_white_pov    : white-POV engine eval AFTER this
                                     move (used for practical-severity
                                     when is_user=True).
      opp_eval_before/after        : engine eval before/after from WHITE
                                     POV (for practical severity on opp
                                     moves — V5 service tracks separately).
      board_before                 : the python-chess Board before move
      played_move                  : chess.Move object of this move
      prev_move                    : chess.Move object of previous move
                                     (for forced-recapture detection)

    Returns SeverityComputation. Caller still applies book-move /
    best-equals-played downgrades and updates the move record.
    """
    # ─── Canonical severity (v92 — single source) ──────────────────
    _sev_classification = classify_severity(
        cp_loss if is_user else opp_cp_loss,
        mover_is_user=bool(is_user),
        user_post_eval_cp=mate_sentinel_eval_cp,
        user_pre_eval_cp=mate_sentinel_eval_before_cp,
    )
    severity = _sev_classification.user_facing_tier
    severity_canonical = _sev_classification.tier

    # ─── Practical severity (v96/v98) ──────────────────────────────
    # classify_severity_practical does its own sign-flip based on
    # mover_is_white — so the evals we pass MUST be white-POV.
    if is_user:
        practical_eval_before = user_eval_before_white_pov
        practical_eval_after = user_eval_after_white_pov
    else:
        practical_eval_before = opp_eval_before
        practical_eval_after = opp_eval_after
    practical = classify_severity_practical(
        cp_loss if is_user else opp_cp_loss,
        mover_is_user=bool(is_user),
        mover_is_white=bool(is_white),
        eval_before_cp=practical_eval_before,
        eval_after_cp=practical_eval_after,
    )

    # ─── Forced recapture (V5 service lines 3076-3082) ─────────────
    # When user recaptures on a square where opp just captured AND
    # only one legal capture exists, the move was forced — caption
    # surfaces as R07_forced_recapture; severity is downgraded to
    # "good" so we don't tag it as a mistake.
    #
    # Bug fix (2026-08-03): "only one piece could recapture here" does
    # NOT mean the recapture itself was safe — it can still hang the
    # recapturing piece to a further capture (confirmed on a real game:
    # black's Qxf3 recapturing White's queen on f3 was the only legal
    # recapture, but immediately lost the queen to White's next capture,
    # 431cp loss). The downgrade is only valid when the engine's own
    # canonical classification agrees this wasn't a real mistake —
    # otherwise a genuine blunder/mistake/serious tier silently became
    # "good" here, which fed into `severity_override` for the Socratic-
    # coaching gate downstream and suppressed it on every qualifying
    # forced-recapture blunder in production (0/12,328 analyzed games
    # had non-null socratic_coaching before this fix).
    is_forced_recapture = False
    if is_user and played_move is not None and prev_move is not None:
        if (board_before.is_capture(played_move)
                and played_move.to_square == prev_move.to_square):
            captures_on_sq = [
                m for m in board_before.legal_moves
                if m.to_square == played_move.to_square
                and board_before.is_capture(m)
            ]
            if len(captures_on_sq) <= 1 and severity_canonical not in ("blunder", "mistake", "serious"):
                is_forced_recapture = True
                severity = "good"

    # --- Best-equals-played sanity downgrade (v159) ----------------
    # You cannot lose centipawns by playing the engine's own top choice,
    # so a cp_loss that says otherwise is internally inconsistent, and
    # captioning the move as a fault contradicts the very move we would
    # recommend ("Opponent's Rxd6 is an inaccuracy. Play Rxd6 ..."
    # shipped to a real user).
    #
    # This used to live inline in game_decryption_v5_service.py gated on
    # `is_user`, so it covered review-side USER moves only. NOTE: PWC does
    # not reach this helper - it calls build_move_teaching_decision, which
    # classifies severity itself, so the same guard is applied there too.
    is_best_equals_played = False
    _best_norm = (best_move_san or "").strip().rstrip("!?+#")
    _played_norm = (played_san or "").strip().rstrip("!?+#")
    if _best_norm and _played_norm and _best_norm == _played_norm:
        is_best_equals_played = True
        if severity_canonical in ("inaccuracy", "mistake", "serious", "blunder"):
            severity = "good" if is_user else "context"
            severity_canonical = "good"

    # --- Mate dominance (v159) -------------------------------------
    # A move that ends the game is never an inaccuracy and never a
    # positional footnote. Board-verified, so right-or-silent.
    played_is_mate = False
    if played_move is not None:
        try:
            _b = board_before.copy(stack=False)
            _b.push(played_move)
            played_is_mate = _b.is_checkmate()
        except Exception:
            played_is_mate = False
    if played_is_mate:
        severity = "good" if is_user else "context"
        severity_canonical = "good"

    # --- Mate preserved (v186) -------------------------------------
    # The sibling guard above handles "this move IS checkmate". This one
    # handles the move before it: a forced mate existed, and after the move
    # a forced mate still exists for the same side. That is not an error,
    # whatever cp_loss says.
    #
    # Mohit 2026-10-05, on a K+2B vs K+P endgame card reading "Bg5 —
    # Blunder — Tactical · missed tactic": "look at it". At depth 22 Be6
    # mates in 9, Ke6 in 10, and his Bg5 in 20. He was mating before the
    # move and mating after it, and we called it a blunder.
    #
    # The cause is that `mate_info` is read NOWHERE in the render path.
    # Severity comes from cp_loss, and in a mate position cp_loss is the
    # gap between two clamped mate scores -- so "mate in 9 became mate in
    # 20" and "you dropped a rook" are the same number to this code.
    # Measured on the rendered cards: 3,966 are tiered as an error while the
    # mover still has a forced mate, 3,770 of them saying BLUNDER, and in
    # 2,609 the mate got FASTER. One player is told "blunder" on three
    # consecutive moves (3da52c5e m36-38) while delivering mate. A lower
    # bound -- 229,374 of 368,160 error-tier cards have no eval row to join
    # to, because move_evaluations stores only user moves.
    #
    # Mate is detected from the evals this function already receives, so
    # there is no new parameter and no second source of truth. The floor is
    # read off the distribution rather than chosen: evals carrying a mate
    # score run 9650..10000 (n=15,184) and evals without one top out at
    # 8308 (n=176,928), with zero overlap either way across 192,112 values.
    # 9000 sits in the empty gap.
    _MATE_EVAL_FLOOR = 9000
    mate_preserved = False
    _mover_sign = 1 if is_white else -1
    _mate_before = (
        practical_eval_before * _mover_sign
        if practical_eval_before is not None else None
    )
    _mate_after = (
        practical_eval_after * _mover_sign
        if practical_eval_after is not None else None
    )
    if (
        not played_is_mate
        and _mate_before is not None
        and _mate_after is not None
        and _mate_before >= _MATE_EVAL_FLOOR
        and _mate_after >= _MATE_EVAL_FLOOR
    ):
        mate_preserved = True
        if severity_canonical in ("inaccuracy", "mistake", "serious", "blunder"):
            severity = "good" if is_user else "context"
            severity_canonical = "good"

    # A quiet king walk in the opening is never "good", whatever the number
    # says. It floors at inaccuracy rather than being pushed higher: the move
    # gave something real away, and the engine is still the authority on HOW
    # much. Mate and forced recaptures are settled above and are untouched.
    if (
        is_user
        and not played_is_mate
        and severity == "good"
        and is_quiet_opening_king_walk(board_before, played_move, full_move_number)
    ):
        severity = "inaccuracy"
        severity_canonical = "inaccuracy"

    return SeverityComputation(
        severity_user_facing=severity,
        severity_canonical=severity_canonical,
        practical=practical,
        is_forced_recapture=is_forced_recapture,
        is_best_equals_played=is_best_equals_played,
        played_is_mate=played_is_mate,
        mate_preserved=mate_preserved,
    )


def inject_user_blunder_detector_facts(
    caption_facts: Dict[str, Any],
    *,
    fen_before: str,
    move_san: str,
    best_move: Optional[str],
    pv_after_best: Optional[List[str]],
    move_number: Optional[int],
    is_user: bool,
    cp_loss: int,
) -> None:
    """Run the v53-v65 user-blunder detector suite and inject their
    facts into caption_facts.

    v100 step A1 (Mohit signoff 2026-05-26 — auto-propagation to PWC):
    extracted from game_decryption_v5_service.py lines 3665-3913 so
    both V5 review AND live_v5_teaching can call it. PWC users
    immediately get v53-v65 detector evidence in captions when
    live_v5_teaching is wired (follow-up commit).

    Gate (same as the V5-service inline block):
        is_user AND best_move AND best_move != move_san AND cp_loss >= 100

    When the gate is closed, returns immediately without touching
    caption_facts. When open, runs 14 detectors in registration order;
    each in its own try/except so one detector's failure cannot block
    others. The R12_blunder.json why_clauses_user predicates read
    these fact keys to render concrete teaching ("Play d5 kicking
    their bishop on e6") instead of engine-speak fallback.

    Detector roster (preserved exactly from V5 service order):
      1.  simulate_clearance_for_attack         (Légal's family)
      2.  simulate_clearance_then_check         (Légal's-Mate, v56)
      3.  simulate_attack_with_tempo            (v57)
      4.  simulate_queen_fork_with_check        (v61)
      5.  simulate_endgame_loose_pawn_grab      (v62)
      6.  simulate_un_developing                (v63 #4)
      7.  simulate_defensive_pawn_push          (v63 #7)
      8.  simulate_knight_outpost               (v63 #11)
      9.  simulate_stop_opponent_pawn_advance   (v63 #14)
      10. simulate_active_defense               (v64 #12)
      11. simulate_same_piece_better_square     (v64 #8)
      12. simulate_discovered_attack_vacating_check  (v64 #6)
      13. simulate_knight_on_rim_in_opening     (v65 #9)
      14. simulate_pawn_kicks_piece             (v65 #10)

    MUTATES caption_facts in place. No return.
    """
    if not (is_user and best_move and best_move != move_san and (cp_loss or 0) >= 100):
        return

    # Lazy-import shape_detectors to keep import cost out of code paths
    # that don't fire this gate (most moves).
    from services.shape_detectors import (
        simulate_clearance_for_attack,
        simulate_clearance_then_check,
        simulate_attack_with_tempo,
        simulate_queen_fork_with_check,
        simulate_endgame_loose_pawn_grab,
        simulate_un_developing,
        simulate_defensive_pawn_push,
        simulate_knight_outpost,
        simulate_stop_opponent_pawn_advance,
        simulate_active_defense,
        simulate_same_piece_better_square,
        simulate_discovered_attack_vacating_check,
        simulate_knight_on_rim_in_opening,
        simulate_pawn_kicks_piece,
    )

    # 1. Clearance-for-attack (Légal's family).
    try:
        _clearance_evs = simulate_clearance_for_attack(fen_before, best_move)
        if _clearance_evs:
            _ev0 = _clearance_evs[0]
            _targets = _ev0.get("targets") or []
            if _targets:
                caption_facts["missed_clearance_attack_square"] = _targets[0]
            _piece = _ev0.get("clearer_piece_type")
            if _piece:
                caption_facts["missed_clearance_attacker_piece"] = _piece
    except Exception:
        pass

    # 2. Clearance-then-check (Légal's-Mate, v56).
    try:
        _ctc_evs = simulate_clearance_then_check(fen_before, best_move)
        if _ctc_evs:
            _e = _ctc_evs[0]
            _piece = _e.get("clearer_piece_type")
            _dest = _e.get("slider_destination_square")
            _follow = _e.get("follow_up_san")
            _king = _e.get("king_square")
            if _piece and _dest and _follow:
                caption_facts["missed_clearance_then_check_piece"] = _piece
                caption_facts["missed_clearance_then_check_destination"] = _dest
                caption_facts["missed_clearance_then_check_follow_up_san"] = _follow
                if _king:
                    caption_facts["missed_clearance_then_check_king_square"] = _king
    except Exception:
        pass

    # 3. Attack-with-tempo (v57).
    try:
        _atw_evs = simulate_attack_with_tempo(
            fen_before, best_move, pv_after_best or [],
        )
        if _atw_evs:
            _e = _atw_evs[0]
            _piece = _e.get("attacked_piece_type")
            _sq = _e.get("attacked_square")
            _follow = _e.get("follow_up_san")
            if _piece and _sq:
                caption_facts["attack_with_tempo_piece"] = _piece
                caption_facts["attack_with_tempo_square"] = _sq
                if _follow:
                    caption_facts["attack_with_tempo_follow_up_san"] = _follow
    except Exception:
        pass

    # 4. Queen-fork-with-check (v61).
    try:
        _qf_evs = simulate_queen_fork_with_check(fen_before, best_move)
        if _qf_evs:
            _e = _qf_evs[0]
            caption_facts["queen_fork_sub_kind"] = _e.get("sub_kind")
            caption_facts["queen_fork_secondary_piece"] = _e.get("secondary_piece")
            caption_facts["queen_fork_secondary_square"] = _e.get("secondary_square")
            caption_facts["queen_fork_king_square"] = _e.get("king_square")
    except Exception:
        pass

    # 5. Endgame loose-pawn grab (v62).
    try:
        _eg_evs = simulate_endgame_loose_pawn_grab(fen_before, best_move)
        if _eg_evs:
            _e = _eg_evs[0]
            caption_facts["endgame_loose_pawn_sub_kind"] = _e.get("sub_kind")
            caption_facts["endgame_loose_pawn_moving_piece"] = _e.get("moving_piece_type")
            caption_facts["endgame_loose_pawn_square"] = _e.get("pawn_square")
    except Exception:
        pass

    # 6. Un-developing (v63 #4).
    try:
        _ud_evs = simulate_un_developing(
            fen_before, move_san, best_move,
            move_number=move_number,
        )
        if _ud_evs:
            _e = _ud_evs[0]
            caption_facts["un_developing_piece"] = _e.get("moving_piece_type")
            caption_facts["un_developing_from"] = _e.get("from_square")
            caption_facts["un_developing_home"] = _e.get("home_square")
    except Exception:
        pass

    # 6b. Missed capture (Mohit fb_ee2ec3abeffd 2026-05-27).
    # When best_move is a CAPTURE that didn't trigger missed_tactic_kind=
    # piece_capture (i.e. small material gain like a pawn), stamp the
    # captured piece + square so why_user_missed_capture can render the
    # real teaching ("Bxc5 wins the pawn on c5") instead of letting
    # positional detectors like defensive_pawn_push fire generic advice.
    # Skipped when missed_tactic_kind already produced piece-level
    # detail — those higher-priority variants render finer-grained
    # captions ("wins the queen on d8").
    if (best_move and "x" in best_move
            and not caption_facts.get("missed_tactic_target_piece")):
        try:
            _board_cap = chess.Board(fen_before)
            _best_mv = _board_cap.parse_san(best_move)
            if _board_cap.is_capture(_best_mv):
                # En-passant: captured pawn isn't on the destination
                # square — locate it one rank behind.
                if _board_cap.is_en_passant(_best_mv):
                    _captured = chess.Piece(chess.PAWN, not _board_cap.turn)
                else:
                    _captured = _board_cap.piece_at(_best_mv.to_square)
                if _captured is not None:
                    caption_facts["missed_capture_target_piece"] = (
                        chess.piece_name(_captured.piece_type)
                    )
                    caption_facts["missed_capture_target_square"] = (
                        chess.square_name(_best_mv.to_square)
                    )
                    # fb_80c1ea9555cb (Parth, 2026-05-31): TRADE detection.
                    # When best_move captures something BUT the capturer
                    # dies to a recapture (e.g. Bxc6 followed by bxc6),
                    # this is a TRADE, not a "free capture." The default
                    # why_user_missed_capture template tail ("Before every
                    # move, scan for free captures — material won is
                    # leverage you keep") is misleading for trades: no
                    # material is "won," the bishop dies. Detect the
                    # trade via the same _mover_dies_on_destination helper
                    # used by Day 1 detector-family fixes, then route to
                    # the trade variant which drops the false claim.
                    try:
                        from services.shape_detectors import _mover_dies_on_destination
                        _post = _board_cap.copy()
                        _post.push(_best_mv)
                        if _mover_dies_on_destination(_post, _best_mv.to_square):
                            caption_facts["best_move_capture_is_trade"] = True
                    except Exception:
                        pass
                    # Sac-awareness (fb_6f2a5ba1f626 reused for R12 why-
                    # clauses): when the BEST move is a capture whose
                    # attacker is worth MORE than the target AND the
                    # destination is defended after the capture, the
                    # best move is a SACRIFICE, not a 'wins the piece'
                    # win. R12 needs this so 'Nxh3+ was better — captures
                    # the pawn on h3. Material won is leverage…' stops
                    # firing on knight sacrifices.
                    # A sacrifice is a move that LOSES material when the
                    # exchange is played out -- not merely a big piece landing
                    # on a defended square.
                    #
                    # The old test was "attacker worth more than target AND
                    # something defends the square afterwards", using
                    # board.attackers(), which is pseudo-legal and does not
                    # play the trade out. Measured over 400 games it fired on
                    # 422 recommended captures and 247 of them (58%) actually
                    # WIN material -- so "it sacrifices your bishop to open up
                    # a strong attack, the attack is worth more than the pawn"
                    # was being said about moves that just win a piece.
                    #
                    # legal_exchange_gain plays every capture on the square,
                    # king recaptures included, which is the same authority the
                    # arrows and the recommended-move reason now use.
                    _attacker_piece = _board_cap.piece_at(_best_mv.from_square)
                    try:
                        _sac_gain = legal_exchange_gain(
                            _board_cap, _best_mv.to_square, _board_cap.turn,
                            first_move=_best_mv,
                        )
                    except (ValueError, TypeError):
                        _sac_gain = None
                    # Not from a position that is already lost. The variant
                    # this fact drives claims "the attack is worth more than
                    # the {piece} you lose", and from a lost position that is
                    # not true -- the engine is picking the best of bad
                    # options, not winning an attack. Measured over 400 games:
                    # 54 of 176 true sacrifices (31%) are played from a mover
                    # eval at or below -300. Uses the existing user_is_losing
                    # flag rather than a new threshold, and note that raw
                    # eval_before is WHITE-relative (measured 97% vs 44%), so
                    # reading its sign directly would have mis-signed every
                    # black-to-move card.
                    if (_sac_gain is not None and _sac_gain < 0
                            and not caption_facts.get("user_is_losing")):
                        _opp = not _board_cap.turn
                        caption_facts["best_move_is_sacrifice"] = True
                        caption_facts["best_move_sac_attacker_piece"] = (
                            chess.piece_name(_attacker_piece.piece_type)
                            if _attacker_piece else "piece"
                        )
                        # Near-king sac: target within 2 squares of enemy king.
                        _enemy_king = _board_cap.king(_opp)
                        if _enemy_king is not None:
                            _dist = chess.square_distance(_best_mv.to_square, _enemy_king)
                            if _dist <= 2 and _captured.piece_type == chess.PAWN:
                                caption_facts["best_move_sac_near_king"] = True
        except Exception:
            pass

    # 6c. "Played took the same piece without check" (Parth fb_0900360fd0e4:
    # 'also explain why bxf3 doesn't work'). Stamped UNCONDITIONALLY when
    # the played move and the engine's best move both capture the SAME
    # square AND best delivers check while played doesn't — even when a
    # higher-priority capture-family fact already fired (missed_tactic,
    # discovered_vac, etc.). Surfaced as a trailing clause appended by
    # build_move_teaching_decision so the existing rich why-clauses keep
    # their main content.
    if best_move and move_san and "x" in best_move and "x" in move_san:
        try:
            _board_pwc = chess.Board(fen_before)
            _b_mv = _board_pwc.parse_san(best_move)
            _p_mv = _board_pwc.parse_san(move_san)
            if (_b_mv.to_square == _p_mv.to_square
                    and (best_move.endswith("+") or best_move.endswith("#"))
                    and not move_san.endswith("+")
                    and not move_san.endswith("#")):
                caption_facts["played_capture_misses_check"] = True
        except Exception:
            pass

    # 7. Defensive pawn push (v63 #7).
    try:
        _dp_evs = simulate_defensive_pawn_push(
            fen_before, move_san, best_move,
            move_number=move_number,
        )
        if _dp_evs:
            _e = _dp_evs[0]
            caption_facts["defensive_pawn_user_san"] = _e.get("user_pawn_san")
            caption_facts["defensive_pawn_best_dev_san"] = _e.get("best_dev_san")
    except Exception:
        pass

    # 8. Knight outpost (v63 #11).
    try:
        _ko_evs = simulate_knight_outpost(fen_before, best_move)
        if _ko_evs:
            _e = _ko_evs[0]
            caption_facts["knight_outpost_destination"] = _e.get("knight_destination")
            caption_facts["knight_outpost_defender_piece"] = _e.get("defender_piece")
            caption_facts["knight_outpost_defender_square"] = _e.get("defender_square")
    except Exception:
        pass

    # 9. Stop opp pawn advance (v63 #14).
    try:
        _so_evs = simulate_stop_opponent_pawn_advance(
            fen_before, move_san, best_move,
        )
        if _so_evs:
            _e = _so_evs[0]
            caption_facts["stop_opp_pawn_blocking_san"] = _e.get("blocking_pawn_san")
            caption_facts["stop_opp_pawn_opp_square"] = _e.get("opp_pawn_square")
    except Exception:
        pass

    # 10. Active-defense (v64 #12).
    try:
        _ad_evs = simulate_active_defense(fen_before, best_move)
        if _ad_evs:
            _e = _ad_evs[0]
            caption_facts["active_defense_defended_piece"] = _e.get("defended_piece")
            caption_facts["active_defense_defended_square"] = _e.get("defended_square")
            caption_facts["active_defense_attacked_piece"] = _e.get("attacked_piece")
            caption_facts["active_defense_attacked_square"] = _e.get("attacked_square")
    except Exception:
        pass

    # 10b. Capture-removes-attacker (Parth fb_80c1ea9555cb, 2026-05-31).
    # Engine's best move captures an opp piece that was attacking a user
    # piece. The capture removes the attacker at the source — distinct
    # tactic from active defense (which adds a defender) or generic
    # capture-the-knight framing (which misses the "why this capture").
    try:
        from services.shape_detectors import simulate_capture_removes_attacker
        _rm_evs = simulate_capture_removes_attacker(fen_before, best_move)
        if _rm_evs:
            _e = _rm_evs[0]
            caption_facts["removed_attacker_target_piece"] = _e.get("removed_attacker_target_piece")
            caption_facts["removed_attacker_target_square"] = _e.get("removed_attacker_target_square")
            caption_facts["removed_attacker_captured_piece"] = _e.get("removed_attacker_captured_piece")
            caption_facts["removed_attacker_captured_square"] = _e.get("removed_attacker_captured_square")
    except Exception:
        pass

    # 11. Same-piece-better-square (v64 #8).
    try:
        _sb_evs = simulate_same_piece_better_square(
            fen_before, move_san, best_move,
        )
        if _sb_evs:
            _e = _sb_evs[0]
            caption_facts["same_piece_better_extra_piece"] = _e.get("extra_piece")
            caption_facts["same_piece_better_extra_square"] = _e.get("extra_square")
            caption_facts["same_piece_better_shared_piece"] = _e.get("shared_piece")
            caption_facts["same_piece_better_shared_square"] = _e.get("shared_square")
    except Exception:
        pass

    # 12. Discovered-attack-vacating-with-check (v64 #6).
    try:
        _dv_evs = simulate_discovered_attack_vacating_check(fen_before, best_move)
        if _dv_evs:
            _e = _dv_evs[0]
            caption_facts["discovered_vac_moved_piece"] = _e.get("moved_piece")
            caption_facts["discovered_vac_slider_piece"] = _e.get("slider_piece")
            caption_facts["discovered_vac_exposed_piece"] = _e.get("exposed_piece")
            caption_facts["discovered_vac_exposed_square"] = _e.get("exposed_square")
    except Exception:
        pass

    # 13. Knight-on-rim in opening (v65 #9).
    try:
        _kr_evs = simulate_knight_on_rim_in_opening(
            fen_before, move_san, best_move,
            move_number=move_number,
        )
        if _kr_evs:
            _e = _kr_evs[0]
            caption_facts["knight_on_rim_square"] = _e.get("knight_square")
    except Exception:
        pass

    # 14. Pawn-kicks-piece (v65 #10).
    try:
        _pk_evs = simulate_pawn_kicks_piece(fen_before, best_move)
        if _pk_evs:
            _e = _pk_evs[0]
            caption_facts["pawn_kicks_piece_type"] = _e.get("kicked_piece_type")
            caption_facts["pawn_kicks_piece_square"] = _e.get("kicked_square")
    except Exception:
        pass

    # 15. Missed discovered attack (2026-09-19).
    #
    # This is the first detector in the product promoted to caption grade on
    # HUMAN semantic review -- 49 positions Mohit ruled one at a time with the
    # board and both lines in front of him, 0 wrong -- rather than on two
    # implementations agreeing. See
    # docs/discovered_attack_caption_promotion_2026_09_19.md.
    #
    # Detector #12 above (simulate_discovered_attack_vacating_check) is the
    # narrow cousin: it only fires when the vacating move gives check. This is
    # the general case, and it carries its own independent payoff verifier.
    #
    # Gated on the live grade rather than on a flag, so the caption cannot
    # outrun its authorization: drop the grade to shadow and this goes silent
    # with no code change.
    try:
        from services.detector_quality import QualityGrade, grade_for
        from services.discovered_attack_puzzle_proof import (
            DISCOVERED_ATTACK_QUALITY_ID,
            build_discovered_attack_proof,
        )

        if grade_for(DISCOVERED_ATTACK_QUALITY_ID) == QualityGrade.CAPTION:
            _da_board = chess.Board(fen_before)
            _da_bundle = build_discovered_attack_proof(
                _da_board.copy(stack=False),
                move_san,
                best_move,
                pv_after_best or [],
                cp_loss,
            )
            if _da_bundle and getattr(_da_bundle.verifier, "verified", False):
                _vf = list(getattr(_da_bundle.verifier, "facts", ()) or ())
                _v = (_vf[0] or {}) if _vf else {}
                _blocker = _da_board.piece_at(
                    chess.parse_square(str(_v.get("vacated_square"))))
                if _v.get("target_square") and _blocker is not None:
                    caption_facts["missed_discovery_blocker_piece"] = (
                        chess.piece_name(_blocker.piece_type))
                    caption_facts["missed_discovery_slider_piece"] = _v.get("slider_piece")
                    caption_facts["missed_discovery_slider_square"] = _v.get("slider_square")
                    caption_facts["missed_discovery_target_piece"] = _v.get("target_piece")
                    caption_facts["missed_discovery_target_square"] = _v.get("target_square")
    except Exception:
        pass


def inject_em_dash_and_trap_context_facts(
    caption_facts: Dict[str, Any],
    *,
    game_trap_fires: Optional[List[Dict[str, Any]]],
    best_move: Optional[str],
    move_san: str,
    is_user: bool,
    cp_loss: int,
    opening_name: Optional[str],
) -> Optional[Tuple[List[Dict[str, Any]], int]]:
    """A2: extract v66 em-dash voice-match + v69 trap-context wiring.

    Mohit signoff 2026-05-26 (auto-propagation arc). Extracted from
    game_decryption_v5_service.py lines 3684-3787 verbatim. Two
    responsibilities bundled because they share the same gate. Order
    of operations preserved EXACTLY:

      v66 em-dash (FIRST): when any of the 17 detector-evidence keys
      are present in caption_facts, set why_clause_em_dash=True so
      R12_blunder uses the em-dash parent variant ("Y was better
      — reason") instead of the two-sentence default.

      v69 trap-context (SECOND): when game_trap_fires contains a
      setter-role fire whose trap_line[0] equals best_move (and
      isn't sprung yet), stamp trap_context_name / _full_name /
      _first_punishment_san / _description + opening_name on
      caption_facts. Returns (trap_line_steps,
      coach_line_length_hint) from data/traps.json for the caller
      to populate the move record's coach_line UI fields.

    Note on the trap_context_name em-dash key: in V5's original
    inline ordering, trap-context runs AFTER em-dash, so a
    trap-only fire (no other detector keys) does NOT trigger
    em-dash voice on the same move. That ordering is preserved
    here — reversing would silently flip user-facing output.

    Gate (identical to V5-service inline block):
        is_user AND best_move AND best_move != move_san AND cp_loss >= 100

    Returns:
      - Tuple of (trap_line_steps, length_hint) when a trap-context
        fire matched and was stamped onto caption_facts. Caller uses
        these to populate the per-move coach_line UI fields.
      - None when the gate was closed OR no trap-context fire matched.
        Caller leaves coach_line fields at their existing values.

    MUTATES caption_facts in place.
    """
    if not (is_user and best_move and best_move != move_san and (cp_loss or 0) >= 100):
        return None

    # ORDER PRESERVATION: original V5 runs em-dash FIRST, then trap-
    # context. trap_context_name appears in the em-dash key list as
    # defensive future-proofing — but in the original code it's NOT
    # set by THIS function call when em-dash is evaluated (trap block
    # hasn't run yet). Reversing the order would silently flip
    # em-dash on trap-only fires. Keep the original order verbatim.

    # v66 em-dash voice-match (line 3684 of V5 service).
    _em_dash_facts = [
        "missed_tactic_kind",
        "missed_clearance_attack_square",
        "missed_clearance_then_check_follow_up_san",
        "attack_with_tempo_piece",
        "queen_fork_sub_kind",
        "endgame_loose_pawn_sub_kind",
        "missed_capture_target_piece",  # Mohit fb_ee2ec3abeffd (2026-05-27)
        "discovered_vac_exposed_square",
        "active_defense_defended_square",
        "same_piece_better_extra_square",
        "un_developing_piece",
        "defensive_pawn_user_san",
        "knight_outpost_destination",
        "stop_opp_pawn_blocking_san",
        "knight_on_rim_square",
        "pawn_kicks_piece_square",
        "shape_pattern_id",
        "trap_context_name",
    ]
    if any(caption_facts.get(_k) for _k in _em_dash_facts):
        caption_facts["why_clause_em_dash"] = True

    # v69 trap-context wiring (line 3713 of V5 service).
    trap_result: Optional[Tuple[List[Dict[str, Any]], int]] = None
    if game_trap_fires:
        for _tf in game_trap_fires:
            if _tf.get("role") != "setter":
                continue
            _tl = _tf.get("trap_line") or []
            if not _tl:
                continue
            if _tf.get("sprung_moves", 0) >= len(_tl):
                continue
            if best_move != _tl[0]:
                continue
            _raw_name = (_tf.get("trap_name") or "").strip()
            # Strip trailing " Punishment" / " Trap" suffixes — they
            # collide with the verb "punishes" in caption templates.
            _display_name = _raw_name
            for _suf in (" Punishment", " Trap"):
                if _display_name.endswith(_suf):
                    _display_name = _display_name[: -len(_suf)].rstrip()
                    break
            caption_facts["trap_context_name"] = _display_name or _raw_name
            caption_facts["trap_context_full_name"] = _raw_name
            caption_facts["trap_context_first_punishment_san"] = _tl[0]
            _desc = (_tf.get("description") or "").strip()
            if _desc:
                caption_facts["trap_context_description"] = _desc
            # When a trap fires, the opening name IS the critical
            # lesson context — per the project memory rule.
            if opening_name:
                caption_facts["opening_name"] = opening_name
            # v70: look up the trap's rich step records (move +
            # explanation per ply) from data/traps.json for the
            # "Play this line" UI animation.
            try:
                from services.trap_library import get_trap_by_name
                _trap_full = get_trap_by_name(_raw_name)
                if _trap_full and _trap_full.get("trap_line"):
                    _trap_steps = _trap_full["trap_line"]
                    trap_result = (_trap_steps, len(_trap_steps))
            except Exception:
                pass
            # First match wins.
            break

    return trap_result


def inject_opp_side_narration_facts(
    caption_facts: Dict[str, Any],
    *,
    fen_before: str,
    board: chess.Board,
    move: chess.Move,
    move_san: str,
    full_move_number: Optional[int],
    is_user: bool,
    opp_cp_loss: int,
    eval_lookup: Dict[str, Dict[str, Any]],
    user_color: str,
    pv_after_played: Optional[List[str]] = None,
) -> Optional[Tuple[List[str], int]]:
    """A3: extract opp-move narration block (v76/v77/v78.4/v80/v80.2).

    Mohit "go for all" 2026-05-26 (auto-propagation arc). Extracted
    verbatim from game_decryption_v5_service.py lines 3341-3530.

    Gate (identical to inline block):
        not is_user AND opp_cp_loss >= 30

    What this does (when the gate opens):
      - v76.2 derive user_best_reply_san from next-position eval:
        best_move first, then pv_after_best[0], then pv_after_played[0],
        validated as legal SAN in the post-opp position.
      - v78.4 build coach_line_moves = [opp_played, user_reply,
        opp_followup, user_continuation] when reply found AND
        opp_cp_loss >= 30. Returns the line for the caller.
      - v77 call detect_opp_move_punishments → opp_user_reply_* facts.
      - v80 call detect_opp_positional_mistake → opp_played_* facts.
      - Stamp user_best_reply_san + _is_forcing + captured_piece_type
        + target_square on caption_facts.
      - v80.2 opp_has_concrete_why = True iff at least one concrete
        fact key got populated (gates softer opp_soft_reply variant
        in R12 select_variant).

    Returns (coach_line_moves, length_hint) when the v78.4 line was
    built; else None. Caller uses to populate per-move coach_line UI.

    eval_lookup is the V5-service per-game dict keyed on FEN-prefix
    (first 4 fields of FEN). PWC currently doesn't have one — pass
    {} and the function returns None silently (no enrichment).

    MUTATES caption_facts in place.
    """

    # A check the opponent cannot profit from: every legal answer also
    # attacks the checking piece. fb_ca8cc3ec9c5f shipped as a bare
    # "Opponent's Qb1+ is a major blunder." with no why at all.
    if not is_user:
        try:
            from services.caption_facts import (
                _opp_check_answered_by_hitting_it as _ocah,
            )
            _pc = _ocah(board, move)
            if _pc:
                caption_facts["opp_check_every_answer_hits_it"] = True
                caption_facts["opp_check_piece"] = _pc["piece"]
                caption_facts["opp_check_square"] = _pc["square"]
                caption_facts["opp_check_answer_count"] = _pc["answer_count"]
        except Exception:
            pass
    if not ((not is_user) and (opp_cp_loss or 0) >= 30):
        return None

    coach_line_result: Optional[Tuple[List[str], int]] = None
    try:
        _post_opp_board = board.copy()
        _post_opp_board.push(move)
        _post_opp_fen_key = " ".join(_post_opp_board.fen().split()[:4])
        _next_eval = eval_lookup.get(_post_opp_fen_key, {})
        # v76.2 — user_best_reply derivation. best_move first, then
        # pv_after_best[0], then pv_after_played[0]. Validate legal
        # SAN to avoid hallucinated punishment lines.
        _user_reply = _next_eval.get("best_move") or None
        if not _user_reply:
            _next_pv_best = _next_eval.get("pv_after_best") or []
            _user_reply = _next_pv_best[0] if _next_pv_best else None
        if not _user_reply:
            _next_pv_played = _next_eval.get("pv_after_played") or []
            _user_reply = _next_pv_played[0] if _next_pv_played else None
        if _user_reply:
            try:
                _post_opp_board.parse_san(_user_reply)
            except Exception:
                _user_reply = None

        # v78.4 / v79.1 — coach_line for opp mistakes (cp_loss >= 30).
        if _user_reply and (opp_cp_loss or 0) >= 30:
            _next_pv_for_line = _next_eval.get("pv_after_best") or []
            _coach_line_moves = [move_san, _user_reply] + list(_next_pv_for_line[:2])
            coach_line_result = (_coach_line_moves, len(_coach_line_moves))

        # v77 — opp move punishment detectors.
        if _user_reply:
            try:
                from services.pattern_catalog import detect_opp_move_punishments
                _next_pv_best_for_punish = _next_eval.get("pv_after_best") or []
                _punish_facts = detect_opp_move_punishments(
                    post_opp_fen=_post_opp_board.fen(),
                    user_best_reply_san=_user_reply,
                    post_opp_pv_after_best=_next_pv_best_for_punish,
                    user_color=user_color,
                    post_opp_eval_before_cp=_next_eval.get("eval_before"),
                )
                if _punish_facts:
                    caption_facts.update(_punish_facts)
                    # The verified recapture/fork explanation names all five
                    # plies. Preserve them in the existing coach-line payload
                    # so every SAN in the caption can be replayed on the board.
                    if _punish_facts.get(
                        "opp_user_reply_unsafe_recapture_pawn_fork"
                    ):
                        _coach_line_moves = [
                            move_san,
                            _user_reply,
                            *list(_next_pv_best_for_punish[:4]),
                        ]
                        coach_line_result = (
                            _coach_line_moves,
                            len(_coach_line_moves),
                        )
            except Exception as _punish_exc:
                logger.info(
                    f"[opp_punish] detect failed m{full_move_number} "
                    f"{move_san}: {_punish_exc}"
                )

        # v80 — opp positional mistake.
        try:
            from services.pattern_catalog import detect_opp_positional_mistake
            _opp_pos_facts = detect_opp_positional_mistake(
                pre_fen=fen_before,
                opp_played_san=move_san,
                move_number=full_move_number,
            )
            if _opp_pos_facts:
                caption_facts.update(_opp_pos_facts)
        except Exception as _opp_pos_exc:
            logger.info(
                f"[opp_positional] detect failed m{full_move_number} "
                f"{move_san}: {_opp_pos_exc}"
            )

        # Stamp user_best_reply + is_forcing + capture facts.
        if _user_reply:
            caption_facts["user_best_reply_san"] = _user_reply
            # The LINE behind that reply, for the picture. Opponent moves carry
            # no engine row of their own -- move_evaluations stores user moves
            # only -- so an opp card's pv_after_played is empty and the
            # sequence builder gets nothing. The continuation is right here in
            # the next position's eval, already used for the coach line, and
            # was simply never handed to the arrows.
            #
            # Mohit 2026-10-06 on the Ng5 card: "the idea is missing, the main
            # idea is bishop takes the pawn and king takes bishop, our knight
            # checks the king and the knight now behind our knight gets
            # captured by our queen, so that's the whole line and arrow doesn't
            # show until there".
            caption_facts["user_reply_pv"] = [_user_reply] + list(
                (_next_eval.get("pv_after_best") or [])[:6]
            )
            if _user_reply.endswith("+") or _user_reply.endswith("#"):
                caption_facts["user_best_reply_san_is_forcing"] = True
            # WHY the recommended reply is good — every recommended move needs its why
            # (feedback_explain_why_recommended_move_good). "Play Bxe2" -> "Play Bxe2 —
            # it trades off his bishop." Board-verified; SEE-gated for material.
            try:
                from services.caption_facts import _recommended_move_why as _rmw
                from services.caption_facts import clearance_reply_why as _crw
                _reply_mv = _post_opp_board.parse_san(_user_reply)
                # A clearance beats the generic why, because the generic one
                # names the wrong motive. On Nf6+ (Mohit 2026-09-28)
                # _recommended_move_why returns "attacks the rook on e8":
                # true, and not why the move is played. The move is played to
                # get White's own knight off d5 so the rook on d1 reaches the
                # loose bishop. Only fires when the follow-up wins something.
                # The line AFTER our reply. It is on THIS move's record as
                # pv_after_played -- [reply, their answer, our payoff, ...] --
                # so the continuation is [1:].
                #
                # Two bugs found here, both by rendering the real game
                # rather than reasoning about it. The first version read
                # _next_eval["pv_after_best"] and got nothing, because an
                # opponent position has no engine entry of its own
                # (move_evaluations stores user moves only) -- so the
                # clearance abstained on exactly the cards it was written
                # for. The second read inputs.pv_after_played, which does not
                # exist in THIS function's scope; the NameError was swallowed
                # by the except below and took the whole narration block with
                # it, silently. Hence a real parameter.
                _reply_line = list(pv_after_played or [])[1:]
                _rwhy = _crw(
                    _post_opp_board,
                    _reply_mv,
                    _reply_line,
                    opp_cp_loss or 300,
                ) or _rmw(_post_opp_board, _reply_mv, True, line=_reply_line)
                if _rwhy:
                    caption_facts["opp_user_reply_why"] = _rwhy
                # WHY THEIR MOVE WAS THE MISTAKE, not just why ours is good.
                # Measured 2026-09-13: of 29,087 opponent mistake/inaccuracy
                # cards, 91% state a verdict and a move but never the reason.
                # When the reply leaves a piece with nowhere safe to go, say so
                # and give the geometry lesson that transfers.
                from services.caption_facts import (
                    _recommended_move_traps_piece as _rmtp,
                )
                # WHICH piece has no defender -- the scan Mohit asked for
                # (fb_f6050ba76406). Separate from the trapped-piece family: here the
                # piece is safe until they take back, and then nothing guards it.
                from services.caption_facts import (
                    _recapture_cost_target_is_undefended as _rctu,
                )
                _undef = _rctu(_post_opp_board, _reply_mv)
                if _undef:
                    caption_facts["opp_reply_exposes_undefended"] = True
                    caption_facts["opp_undefended_piece"] = _undef["piece"]
                    caption_facts["opp_undefended_square"] = _undef["square"]
                _trap = _rmtp(_post_opp_board, _reply_mv)
                if _trap:
                    caption_facts["opp_reply_traps_piece"] = True
                    caption_facts["opp_trapped_piece"] = _trap["piece"]
                    caption_facts["opp_trapped_square"] = _trap["square"]
                    caption_facts["opp_trapped_escape_count"] = _trap["escape_count"]
                    caption_facts["opp_trapped_on_rim"] = _trap.get("on_rim")
                    caption_facts["opp_trapped_lesson"] = _trap["lesson"]
            except Exception:
                pass
            if "x" in _user_reply:
                try:
                    _ur_move = _post_opp_board.parse_san(_user_reply)
                    _captured = _post_opp_board.piece_at(_ur_move.to_square)
                    if _captured:
                        # Only frame as "they drop the X / take it" when the
                        # user's capture actually WINS material — not an even
                        # trade. Parth fb_4e0609c302bb: "drop the pawn" misfired
                        # on c6 -> dxc6, an even pawn trade (engine even preferred
                        # O-O). Gate (SEE-lite, one ply): free (no recapturer) OR
                        # the captured piece is worth more than the capturing one.
                        _VAL = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3,
                                chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 100}
                        _b2 = _post_opp_board.copy()
                        _b2.push(_ur_move)
                        _recapturers = _b2.attackers(_b2.turn, _ur_move.to_square)
                        _atk_pt = _post_opp_board.piece_at(_ur_move.from_square)
                        _atk_val = _VAL.get(_atk_pt.piece_type, 0) if _atk_pt else 0
                        _victim_val = _VAL.get(_captured.piece_type, 0)
                        _wins_material = (not _recapturers) or (_victim_val > _atk_val)
                        if _wins_material:
                            _piece_name = chess.piece_name(_captured.piece_type)
                            caption_facts["user_best_reply_captures_piece_type"] = _piece_name
                            # captured_piece_type is about to stop meaning "what
                            # THIS move took" and start meaning "what the reply
                            # takes". The floor sentence "Your opponent takes
                            # the X" needs the first meaning: 9a1bc553 m21, the
                            # opponent's Nxg3 took a bishop, the reply Nxg3
                            # takes the knight, and the card said "takes the
                            # knight" (hand grade 2026-11-06). Keep the move's
                            # own capture under its own name.
                            caption_facts.setdefault(
                                "played_captured_piece_type",
                                caption_facts.get("captured_piece_type"))
                            caption_facts["captured_piece_type"] = _piece_name
                            caption_facts["target_square"] = chess.square_name(_ur_move.to_square)
                except Exception:
                    pass
    except Exception:
        pass

    # v80.2 — opp_has_concrete_why. Set ONLY when a concrete detector
    # fact got populated. R12 select_variant uses this to route the
    # NOT-concrete case to opp_soft_reply ("Opponent's Nc3 — engine
    # has a slight preference here. Best reply: Nc6.") instead of
    # the overclaiming "Opponent's Nc3 is an inaccuracy" framing.
    _concrete_fact_keys = (
        "opp_user_reply_unsafe_recapture_pawn_fork",
        "opp_user_reply_queen_fork_sub_kind",
        "opp_user_reply_clearance_follow_up_san",
        "opp_user_reply_clearance_attack_square",
        "opp_user_reply_attack_piece",
        "opp_user_reply_kicks_piece_type",
        "opp_user_reply_endgame_pawn_sub_kind",
        "captured_piece_type",
        "opp_played_wing_pawn_san",
        "opp_played_knight_on_rim_san",
        "opp_played_queen_early_san",
        "opp_played_un_developed_san",
    )
    has_concrete = any(caption_facts.get(_k) for _k in _concrete_fact_keys)
    # Pattern #2 (Mohit 2026-05-26 game_692ab776c5b1 m5 c5): tactic_kind
    # is concrete only when R12 has a template variant for the kind —
    # "mate" → why_opp_user_finds_mate, "piece_capture" → why_opp_user_wins_piece.
    # "material" has no template (it's a dead flag from detect_missed_tactic's
    # "honest material gain" fallback) and was previously promoting thin opp
    # inaccuracies past the cp<100 suppression gate.
    if caption_facts.get("opp_user_reply_tactic_kind") in ("mate", "piece_capture"):
        has_concrete = True
    if has_concrete:
        caption_facts["opp_has_concrete_why"] = True

    return coach_line_result


def _coach_capture_words(
    board_before: chess.Board,
    move: chess.Move,
    student_color: chess.Color,
    prev_move_san: Optional[str],
    better_reply: bool = False,
) -> Tuple[str, str]:
    """(words, hint) for a coach capture, in the order a student needs it: what
    was taken, whether it can be taken back, then what is attacked next.

    Board and exchange arithmetic only, so every clause is checkable. Added
    2026-12-09: over 86 real coach games 102 of 324 captures never said that
    anything was captured ("Bxd4 attacks your knight on c3" while a knight had
    just been lost on d4).
    """
    from coach_play.coach_blunder_guard import (
        _lva_capture, _see_on_square, piece_value_cp, see_gain,
    )
    name = chess.piece_name
    en_passant = board_before.is_en_passant(move)
    captured = chess.PAWN if en_passant else board_before.piece_type_at(move.to_square)
    if captured is None:
        return "", ""
    hint = "Before you reply: is anything else of yours loose?"
    san = board_before.san(move).rstrip("+#")
    to_name = chess.square_name(move.to_square)
    board = board_before.copy(stack=False)
    board.push(move)

    # 1. What was taken. "takes back" only when the student's own last move was
    # this piece capturing on this very square.
    prev = str(prev_move_san or "").rstrip("+#!?")
    letter = {"N": chess.KNIGHT, "B": chess.BISHOP, "R": chess.ROOK,
              "Q": chess.QUEEN, "K": chess.KING}
    takes_back = (
        not en_passant and "x" in prev and prev.endswith(to_name)
        and letter.get(prev[0], chess.PAWN) == captured
    )
    if takes_back:
        text = f"{san} takes back: your {name(captured)} on {to_name} is gone"
    elif en_passant:
        text = f"{san} takes your {name(captured)} in passing"
    else:
        text = f"{san} takes your {name(captured)} on {to_name}"
    if move.promotion:
        text += f" and becomes a {name(move.promotion)}"
    if board.is_check():
        text += ", with check"

    # 2. Can it be taken back, and does that hold up?
    recaptures = {}
    for reply in board.legal_moves:
        if reply.to_square == move.to_square:
            value = see_gain(board, reply)
            kept = recaptures.get(reply.from_square)
            if kept is None or value > kept:
                recaptures[reply.from_square] = value
    if not recaptures:
        # After an even swap this is nothing new, so only say it of a loss.
        text += "." if takes_back else ", and you cannot take back."
    else:
        taker_sq, gain = max(
            recaptures.items(),
            key=lambda kv: (kv[1], -piece_value_cp(board.piece_type_at(kv[0]))),
        )
        taker = name(board.piece_type_at(taker_sq))
        text += "."
        if gain > 0:
            # Which piece is best is a choice for the student.
            if len(recaptures) == 1:
                text += f" You can take back with your {taker}."
            else:
                text += " You can take back."
            if better_reply:
                # The engine's word, from the analysis the coach's turn ran.
                # Never which move: finding it is the student's.
                return text[:-1] + ", but you have a better move.", (
                    "Can you find it before you take back?")
            return text, "Look one move further: what could the coach play after that?"
        # The exchange runs on: name what takes next, read off the board.
        after = board.copy(stack=False)
        after.push(next(
            m for m in board.legal_moves
            if m.from_square == taker_sq and m.to_square == move.to_square
        ))
        guard = _lva_capture(after, move.to_square)
        if guard is not None:
            text += (
                f" Your {taker} can take back, but the coach's "
                f"{name(after.piece_type_at(guard.from_square))} guards {to_name}."
            )
            hint = "Count what each side gives up before you take."

    # 3. What is next. Only when the piece stands, and only a piece the coach
    # would really win (an exchange count, not a line drawn on the board).
    if not board.is_check():
        coach_next = board.copy(stack=False)
        coach_next.push(chess.Move.null())
        worst = None
        for target_sq in board.attacks(move.to_square):
            target = board.piece_at(target_sq)
            if (target is None or target.color != student_color
                    or target.piece_type == chess.KING):
                continue
            hit = chess.Move(move.to_square, target_sq)
            if not coach_next.is_legal(hit):
                continue
            if see_gain(coach_next, hit) <= 0:
                continue
            value = piece_value_cp(target.piece_type)
            if worst is None or value > worst[0]:
                worst = (value, target, target_sq)
        if worst is not None and worst[1].piece_type != chess.PAWN:
            text += (
                f" Your {name(worst[1].piece_type)} on "
                f"{chess.square_name(worst[2])} is attacked too."
            )
            hint = f"What will you do about your {name(worst[1].piece_type)}?"
    return text, hint


def inject_coach_move_facts(
    caption_facts: Dict[str, Any],
    *,
    board_before: chess.Board,
    move: chess.Move,
    user_color: str,
    coach_move_context: Optional[Dict[str, Any]],
    prev_move_san: Optional[str] = None,
) -> None:
    """Stamp the deterministic facts the central layer needs to produce
    PWC `coach_move_coaching` payload — the structured shape that
    `smart_coaching.generate_smart_coach_explanation` produces today via
    an LLM call (and hallucinates on, per fb_bb79d2445dc1).

    Mohit 2026-05-26: "the coach move should also come from the central
    layer, i can't afford to have 2 sources." See
    [[one-source-of-truth-for-coaching]].

    No-op when coach_move_context is None. Otherwise stamps:
      - coach_move_is_active: True (gate flag for downstream)
      - coach_intent: v2 teaching_goal label (may be None when no v2)
      - coach_v2_label: pass-through UI badge
      - coach_v2_why: short reason string from v2 selector
      - coach_v2_sub_scores: dict of v2 sub-metrics (capture_punishment,
        undefended, attacks_undefended, etc.)
      - coach_attack_targets: list of {piece, square, defender_count}
        for opp pieces the moved piece now attacks
      - coach_target_was_undefended: True iff the move was a capture and
        the captured square had no defenders BEFORE the move (free piece)
      - coach_was_castling: True iff the move was castling
      - coach_castling_side: "kingside" / "queenside" / None
      - student_can_exploit: dict of post-move opportunities for student
        (hanging coach pieces, available forks). Empty dict when nothing.

    Gate semantics (post-PR-5 2026-05-26):
      - coach_move_context is None  -> no-op (V5 review path).
      - coach_move_context is dict  -> R17 fires. When the dict has
        v2:True, the intent variants apply. When v2 is missing/False
        the deterministic facts still flow through and R17 picks the
        terminal coach_quiet_repositioning variant.

    Per [[one-source-of-truth-for-coaching]]: every PWC engine move
    must produce narration deterministically, even without a v2
    teaching signal. The terminal R17 variant + the board-state-aware
    fact stamping below ensures coverage.

    Pure function. Mutates caption_facts in place. No side effects.
    """
    if coach_move_context is None:
        return

    caption_facts["coach_move_is_active"] = True
    caption_facts["coach_intent"] = coach_move_context.get("teaching_goal") or None
    caption_facts["coach_v2_label"] = coach_move_context.get("v2_label") or None
    caption_facts["coach_v2_why"] = coach_move_context.get("why_instructive") or ""
    breakdown = coach_move_context.get("v2_breakdown") or {}
    sub = breakdown.get("sub_scores") if isinstance(breakdown, dict) else None
    caption_facts["coach_v2_sub_scores"] = sub if isinstance(sub, dict) else {}

    coach_color = board_before.piece_at(move.from_square)
    coach_color = coach_color.color if coach_color else None
    student_color = chess.WHITE if user_color == "white" else chess.BLACK

    # Castling — record side for template selection.
    is_castling = board_before.is_castling(move)
    caption_facts["coach_was_castling"] = is_castling
    if is_castling:
        side = "kingside" if chess.square_file(move.to_square) > 4 else "queenside"
        caption_facts["coach_castling_side"] = side
    else:
        caption_facts["coach_castling_side"] = None

    # FORCED ESCAPE — the coach was in check, so it did not CHOOSE this move;
    # the rules did. Calling that "improving the piece's position" or
    # "developing the knight" is praise for something nobody decided. Both
    # halves are proved from the board, no engine: R99's Bd7 and R100's Nd8
    # each had exactly three legal replies (report_2026-12-14). Counted with
    # python-chess, never by eye.
    caption_facts["coach_was_in_check"] = board_before.is_check()
    caption_facts["coach_reply_count"] = board_before.legal_moves.count()

    # RETREAT detection — a developed piece fleeing a square the student attacks is a
    # RETREAT, not "development". Without this, a bishop chased home (Bg4 -> Bc8 after
    # h3) reads as "developing to an active diagonal" — the OPPOSITE of the truth, and
    # it dresses a forced passive retreat up as a good move. fb 2026-06-27.
    caption_facts["coach_move_is_retreat"] = False
    _mp = board_before.piece_at(move.from_square)
    if (_mp is not None and not is_castling
            and _mp.piece_type in (chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN)
            and not board_before.is_capture(move)):
        _val = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9}
        _pv = _val.get(_mp.piece_type, 0)
        _atk = board_before.attackers(student_color, move.from_square)
        _def = board_before.attackers(coach_color, move.from_square)
        _min_atk = min((_val.get(board_before.piece_at(s).piece_type, 0) for s in _atk), default=99)
        # Forced retreat: the piece sat on a square the student attacks with something
        # it can't safely ignore (a cheaper-or-equal attacker, or it's undefended).
        if _atk and (_min_atk <= _pv or not _def):
            caption_facts["coach_move_is_retreat"] = True
            caption_facts["coach_retreat_from"] = chess.square_name(move.from_square)
            caption_facts["coach_retreat_piece"] = chess.piece_name(_mp.piece_type)

    # SOUNDNESS — does the coach's move hang material (net SEE) to the student? A
    # "fork" / threat whose own piece can just be captured is NOT a threat — it's a
    # blunder, and we must never narrate it as a good double-attack ("Qxf6 — attacking
    # two of your pieces" while Bxf6 just wins the queen). Mohit 2026-06-27. The fork/
    # threat variants gate on this; an unsound coach move gets the honest overreach line.
    caption_facts["coach_move_is_sound"] = True
    caption_facts["coach_best_reply_takes_the_loose_piece"] = False
    try:
        from coach_play.coach_blunder_guard import material_hung_after
        _worst_hang, _worst_cap = material_hung_after(board_before, move)
        if _worst_hang >= 300:
            caption_facts["coach_move_is_sound"] = False
            # "the piece it just moved can be taken" is only true when that is
            # the piece that hangs; otherwise something else was left loose.
            caption_facts["coach_left_piece_loose"] = bool(
                _worst_cap is not None and _worst_cap.to_square != move.to_square
            )
            # Both "look for the capture" variants gate on this. material_hung_
            # after is a static count of wood: it says Bxh8 wins a rook and
            # cannot see that ...Nxc2+ forks king and rook, so taking scores
            # -3.69 against -2.44 for the quiet move. The tester was sent after
            # that rook (report_2026-12-14, item 5). One search, run when the
            # move was played, answers what the count cannot.
            #
            # The test is the SQUARE, not the move. Measured over 60 positions
            # where the count said a piece was free: the engine played the exact
            # capture in 42, took the SAME SQUARE with a different piece in 15,
            # and did something else in 3. The card never says which piece
            # takes, so those 15 are true and keep their card; the 3 are the
            # tester's case and lose it.
            _reply_uci = (coach_move_context.get("student_best_reply_uci") or "").strip()
            if _reply_uci and _worst_cap is not None:
                try:
                    _after = board_before.copy()
                    _after.push(move)
                    _reply = chess.Move.from_uci(_reply_uci)
                    caption_facts["coach_best_reply_takes_the_loose_piece"] = bool(
                        _after.is_legal(_reply)
                        and _after.is_capture(_reply)
                        and _reply.to_square == _worst_cap.to_square
                    )
                except Exception:
                    pass
    except Exception:
        pass

    if board_before.is_capture(move):
        try:
            (caption_facts["coach_capture_words"],
             caption_facts["coach_capture_hint"]) = _coach_capture_words(
                board_before, move, student_color, prev_move_san,
                better_reply=bool(coach_move_context.get("better_reply")),
            )
        except Exception:
            logger.exception("[caption_pipeline] coach capture words failed")
            caption_facts["coach_capture_words"] = ""
    caption_facts["coach_promotes"] = bool(move.promotion)
    if move.promotion:
        caption_facts["coach_promotes_to"] = chess.piece_name(move.promotion)

    # Was the captured square undefended BEFORE the move? Free piece
    # vs trade is a core teaching distinction smart_coaching surfaces
    # via SEE; we expose it as a boolean for template predicates.
    target_was_undefended = False
    if board_before.is_capture(move) and not board_before.is_en_passant(move):
        defenders = board_before.attackers(
            not coach_color, move.to_square
        ) if coach_color is not None else chess.SquareSet()
        # Filter out the captured piece itself (its own square defends
        # nothing relevant for this question).
        defenders.discard(move.to_square)
        target_was_undefended = len(defenders) == 0
    caption_facts["coach_target_was_undefended"] = target_was_undefended

    # What does the moved piece NOW attack? Compute post-move attack set
    # against opp (student) non-king pieces, with defender counts so the
    # template can distinguish "free attack" from "pressure on defended".
    board_after = board_before.copy()
    try:
        board_after.push(move)
    except Exception:
        # Shouldn't happen — move was already validated by extract_facts.
        # Defensive: stamp empties and bail.
        caption_facts["coach_attack_targets"] = []
        caption_facts["student_can_exploit"] = {}
        caption_facts["student_nothing_is_attacked"] = False
        return

    # Is the board really quiet for the student? A caption told them "Nothing
    # of yours is attacked" out of a file that cannot see the position. Proved
    # from the board only, no engine: measured p50 0.07 ms, p99 1.9 ms, max
    # 18.4 ms over 2,400 positions. False whenever it is not proved.
    try:
        from services.quiet_board_proof import nothing_of_the_students_is_attacked
        caption_facts["student_nothing_is_attacked"] = (
            nothing_of_the_students_is_attacked(board_after, student_color)
        )
    except Exception:
        caption_facts["student_nothing_is_attacked"] = False

    # Piece values for the "is this a REAL threat?" filter below.
    _PIECE_VAL = {
        chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3,
        chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 100,
    }
    coach_attack_targets: List[Dict[str, Any]] = []
    if coach_color is not None:
        moved_piece_after = board_after.piece_at(move.to_square)
        moved_val = _PIECE_VAL.get(
            moved_piece_after.piece_type, 0) if moved_piece_after else 0
        moved_attacks = board_after.attacks(move.to_square)
        for target_sq in moved_attacks:
            target_piece = board_after.piece_at(target_sq)
            if (target_piece is None
                    or target_piece.color == coach_color
                    or target_piece.piece_type == chess.KING):
                continue
            defenders = board_after.attackers(student_color, target_sq)
            attackers = board_after.attackers(coach_color, target_sq)
            target_val = _PIECE_VAL.get(target_piece.piece_type, 0)
            # Only narrate a REAL threat. A target is genuinely threatened
            # iff it is undefended (can simply be taken) OR the attacking
            # piece is worth <= the target (a lower/equal-value attacker
            # forces the target to move or be lost in the trade). A more-
            # valuable piece "attacking" a DEFENDED lesser piece wins
            # nothing — e.g. a queen attacking a thrice-defended pawn is
            # NOT a threat, just geometry. Stamping it as an "attack"
            # produced false coach captions ("Qg5 — attacks your pawn on
            # d2") that students correctly reject. fb_fa7db491c527.
            is_real_threat = (len(defenders) == 0) or (moved_val <= target_val)
            if not is_real_threat:
                continue
            coach_attack_targets.append({
                "piece": chess.piece_name(target_piece.piece_type),
                "square": chess.square_name(target_sq),
                "defender_count": len(defenders),
                "attacker_count": len(attackers),
            })
    # The most valuable target is the one the card names.
    coach_attack_targets.sort(
        key=lambda t: -_PIECE_VAL.get(chess.PIECE_NAMES.index(t["piece"]), 0)
    )
    caption_facts["coach_attack_targets"] = coach_attack_targets

    # What can the STUDENT exploit? Hanging coach pieces, fork chances.
    # Reuses the existing pattern_detectors module — same primitives
    # smart_coaching._scan_opportunities calls today (lines 1129-1149).
    student_opportunities: Dict[str, Any] = {}
    try:
        from coach_play.teaching.pattern_detectors import (
            find_hanging_pieces, find_fork_opportunities,
        )
        if coach_color is not None:
            hanging, underdefended = find_hanging_pieces(
                board_after, victim_color=coach_color
            )
            # Only surface a hanging/underdefended coach piece the student can
            # ACTUALLY take right now — there must be a LEGAL student move that
            # captures on that square. Drops pieces that are geometrically
            # attacked but uncapturable this move; the canonical case is the
            # student being in CHECK (only check-evasions are legal), where a
            # coach bishop on a3 reads as "undefended" yet Bxa3 is illegal. The
            # checker itself stays — e.g. Qxd8+ leaves the queen on d8 undefended
            # and Kxd8 is a legal evasion, so "capture the checker" is correct.
            # Verified on the Qxd8+ coach-card screenshot, 2026-06-25.
            _legal_capture_sqs = {
                m.to_square for m in board_after.legal_moves
                if board_after.is_capture(m)
            }
            hanging = [h for h in hanging if h.square in _legal_capture_sqs]
            underdefended = [
                h for h in underdefended if h.square in _legal_capture_sqs
            ]
            if hanging:
                student_opportunities["coach_hanging_pieces"] = [
                    {"piece": chess.piece_name(h.piece_type),
                     "square": chess.square_name(h.square)}
                    for h in hanging
                ]
            if underdefended:
                student_opportunities["coach_underdefended_pieces"] = [
                    {"piece": chess.piece_name(h.piece_type),
                     "square": chess.square_name(h.square)}
                    for h in underdefended
                ]
            forks = find_fork_opportunities(
                board_after, forker_color=student_color
            )
            if forks:
                student_opportunities["student_fork_chance_count"] = len(forks)
    except Exception:
        # pattern_detectors is best-effort; if it crashes we just don't
        # populate student_can_exploit. Template falls back gracefully.
        pass
    caption_facts["student_can_exploit"] = student_opportunities


# ── Verified-caption rollout flag ───────────────────────────────────
# docs/caption_production_rollout_scope.md. When true,
# inject_good_move_reason_facts may emit the board-verified "attacks"
# reason for near-best QUIET moves that create a real new threat on an
# enemy piece (the "a4 could be hitting a piece on b5" gap). Purely
# additive — only fires where the good-move cascade would otherwise be
# silent, so it changes nothing else. Default OFF; flip server-side after
# the measured coverage / zero-false-claims report. 2026-07-08.
_VERIFIED_CAPTIONS = os.getenv("VERIFIED_CAPTIONS", "false").strip().lower() in (
    "1", "true", "yes", "on",
)


def inject_good_move_reason_facts(
    caption_facts: Dict[str, Any],
    *,
    board_before: chess.Board,
    move: chess.Move,
    move_san: str,
    mover_is_user: bool,
    cp_loss: int,
    best_move_san: Optional[str],
    phase: str,
) -> None:
    """Stamp a SAFE, deterministic 'why' for a user move that equals the
    engine's best (cp_loss == 0) so R15_good_move can teach instead of just
    asserting "strongest move here." Parth fb_ba9db31ae393: "Best move. but
    why?"

    Cardinal rule (a wrong reason is worse than a terse one): only stamp a
    reason when it is UNAMBIGUOUS from the board. Categories, first match:
      - capture       : names the piece taken (always literally true)
      - central_break : a pawn pushed to a central square that attacks an
                        enemy pawn — contesting the center
      - develop       : opening only, a minor piece leaving its back rank
      - (none)        : leave unset → R15 falls back to "strongest move here"

    Leaves `good_move_reason` unset for everything else (quiet maneuvers,
    king walks, prophylaxis, rook lifts) — those have no safe one-line why.
    """
    caption_facts.setdefault("good_move_reason", None)
    if not mover_is_user:
        return
    # R15 territory: user move with cp_loss < 30 (near-best). Yellow-
    # bucket extension 2026-05-28: was previously gated on
    # 'played == best AND cp_loss == 0', which left near-best moves
    # (cpl 1-29) silent. Now fires for any near-best user move; R15's
    # default still only renders 'strongest move here' when cpl == 0.
    if int(cp_loss or 0) >= 30:
        return
    if move.promotion:
        return                           # a new queen is the news, not the squares it looks at

    mover_color = board_before.turn

    # 1) Capture — name what was taken. Literally true even for trades/sacs;
    #    we only claim "takes", never "wins material".
    try:
        if board_before.is_en_passant(move):
            caption_facts["good_move_reason"] = "capture"
            caption_facts["good_move_captured_piece"] = "pawn"
            caption_facts["good_move_captured_square"] = chess.square_name(move.to_square)
            return
        if board_before.is_capture(move):
            cap = board_before.piece_at(move.to_square)
            if cap is not None:
                caption_facts["good_move_reason"] = "capture"
                caption_facts["good_move_captured_piece"] = chess.piece_name(cap.piece_type)
                caption_facts["good_move_captured_square"] = chess.square_name(move.to_square)
                return
    except Exception:
        pass

    moved = board_before.piece_at(move.from_square)
    if moved is None:
        return

    # 2) Pawn break — an advanced pawn push that attacks an enemy pawn. ONLY the
    #    d/e files are a true "fight for the center"; c/f and flank pushes (like
    #    f5 hitting g4) are PAWN BREAKS that open lines — calling those "fights
    #    for the center" was the mislabel Parth flagged (30.f5). Split by file and
    #    name the pawn being struck. 2026-06-23.
    if moved.piece_type == chess.PAWN:
        to_file = chess.square_file(move.to_square)   # 0=a .. 7=h
        to_rank = chess.square_rank(move.to_square)   # 0=rank1 .. 7=rank8
        advanced = (
            (mover_color == chess.WHITE and to_rank >= 3)  # rank 4+
            or (mover_color == chess.BLACK and to_rank <= 4)  # rank 5-
        )
        if advanced:
            try:
                after = board_before.copy()
                after.push(move)
                _hit_sq = next(
                    (sq for sq in after.attacks(move.to_square)
                     if (p := after.piece_at(sq)) is not None
                     and p.color != mover_color and p.piece_type == chess.PAWN),
                    None)
            except Exception:
                _hit_sq = None
            if _hit_sq is not None:
                if to_file in (3, 4):  # d, e — true center
                    caption_facts["good_move_reason"] = "central_break"
                else:                  # c/f + flank — a pawn break, not center
                    caption_facts["good_move_break_square"] = chess.square_name(_hit_sq)
                    caption_facts["good_move_reason"] = "pawn_break"
                return

    # 3) Bishop-pair trade offer (Parth fb_bdff53b7e4d9). A bishop moves
    # to attack an enemy bishop AND opponent has the bishop pair (one
    # bishop on each square colour). Trading removes that advantage —
    # a concrete principle a 600-1500 player can apply going forward.
    if moved.piece_type == chess.BISHOP:
        enemy_color = not mover_color
        enemy_bishops = list(board_before.pieces(chess.BISHOP, enemy_color))
        if len(enemy_bishops) >= 2:
            # Square colour parity: a1=(0,0)=0=dark; odd sum = light.
            has_light = any(
                (chess.square_file(s) + chess.square_rank(s)) % 2 == 1
                for s in enemy_bishops
            )
            has_dark = any(
                (chess.square_file(s) + chess.square_rank(s)) % 2 == 0
                for s in enemy_bishops
            )
            if has_light and has_dark:
                # Does the moved bishop now attack one of those bishops?
                try:
                    after = board_before.copy()
                    after.push(move)
                except Exception:
                    after = None
                if after is not None:
                    for sq in after.attacks(move.to_square):
                        target = after.piece_at(sq)
                        if (target is not None
                                and target.color == enemy_color
                                and target.piece_type == chess.BISHOP):
                            sq_parity = (chess.square_file(sq) + chess.square_rank(sq)) % 2
                            color_name = "light" if sq_parity == 1 else "dark"
                            caption_facts["good_move_reason"] = "bishop_pair_trade"
                            caption_facts["good_move_trade_target_color"] = color_name
                            return

    # 4) Controls key squares (Parth fb_b250249f7724 / fb_fa464cae3b84):
    # the move puts a piece on a square that attacks one or more KEY
    # central / semi-central squares. Captures Parth's "c6 controls b5
    # and d5" pattern. Two safety thresholds:
    #   PAWN: attacks >= 1 KEY square — pawn structure is permanent, so
    #     "controls X" is meaningful even if another piece also covers
    #     X (the pawn locks the square in).
    #   PIECE (knight/bishop/rook/queen): attacks >= 2 KEY squares
    #     NEWLY (not already covered by the user before the move) — for
    #     mobile pieces, "controls" only teaches when it's a NEW
    #     positional gain. Avoids the queen-moves-but-still-attacks-its-
    #     own-old-square artifact.
    # Skip captures and checks (those moves have their own stories).
    try:
        if board_before.is_capture(move) or board_before.gives_check(move):
            pass  # skip — capture/check have their own caption stories
        else:
            # Central + semi-central squares (rank 4-5, files c-f).
            _KEY_SQUARES = [
                chess.square(f, r) for f in (2, 3, 4, 5) for r in (3, 4)
            ]
            after = board_before.copy()
            after.push(move)
            now_attacks = set(after.attacks(move.to_square))
            controlled: List[str] = []
            if moved.piece_type == chess.PAWN:
                # Pawn rule: just attack >= 1 key square (no "newly" filter).
                for ksq in _KEY_SQUARES:
                    if ksq not in now_attacks:
                        continue
                    occupant = after.piece_at(ksq)
                    if occupant is not None and occupant.color == mover_color:
                        continue  # we already own that square
                    controlled.append(chess.square_name(ksq))
                _min_required = 1
            else:
                # Piece rule: >= 2 NEWLY attacked key squares.
                before_user_attacks = set()
                for sq in chess.SQUARES:
                    p = board_before.piece_at(sq)
                    if p is not None and p.color == mover_color:
                        before_user_attacks |= set(board_before.attacks(sq))
                for ksq in _KEY_SQUARES:
                    if ksq not in now_attacks:
                        continue
                    if ksq in before_user_attacks:
                        continue  # already controlled
                    occupant = after.piece_at(ksq)
                    if occupant is not None and occupant.color == mover_color:
                        continue
                    controlled.append(chess.square_name(ksq))
                _min_required = 2
            if len(controlled) >= _min_required:
                caption_facts["good_move_reason"] = "controls_key_squares"
                caption_facts["good_move_controlled_squares"] = " and ".join(
                    [", ".join(controlled[:-1]), controlled[-1]] if controlled[1:] else controlled)
                return
    except Exception:
        pass

    # 5) Supports own central pawn (Parth fb_dc63587ede08-class). Move
    # adds a defender to a CENTRAL user pawn (d4/e4 for white,
    # d5/e5 for black) that was previously UNDEFENDED. Conservative:
    # only fires when defender count goes 0 -> 1, so we celebrate the
    # FIRST defender (real teaching) and not over-protection 1->2 or
    # queen relocations that just shuffle which piece defends.
    try:
        if not (board_before.is_capture(move) or board_before.gives_check(move)):
            central_pawn_squares = (
                (chess.D4, chess.E4) if mover_color == chess.WHITE
                else (chess.D5, chess.E5)
            )
            after = board_before.copy()
            after.push(move)
            for pawn_sq in central_pawn_squares:
                p = after.piece_at(pawn_sq)
                if (p is None or p.piece_type != chess.PAWN
                        or p.color != mover_color):
                    continue
                before_defenders = board_before.attackers(mover_color, pawn_sq)
                # The pawn itself doesn't count as its own defender.
                before_defenders.discard(pawn_sq)
                after_defenders = after.attackers(mover_color, pawn_sq)
                after_defenders.discard(pawn_sq)
                if len(before_defenders) == 0 and len(after_defenders) >= 1:
                    # Newly defended. Confirm the played move IS the new
                    # defender (avoid edge cases where some other piece
                    # happened to start defending — unlikely but defensive).
                    if move.to_square in after_defenders:
                        caption_facts["good_move_reason"] = "supports_central_pawn"
                        caption_facts["good_move_supported_pawn_square"] = chess.square_name(pawn_sq)
                        return
    except Exception:
        pass

    # 6) Connects rooks. Move clears the user's back rank between two
    # rooks: before the move there WAS at least one user piece on the
    # back rank between the two rooks; after, the squares are clear and
    # the rooks see each other. Edge case but cleanly verifiable.
    try:
        if not board_before.is_capture(move):
            back_rank = 0 if mover_color == chess.WHITE else 7
            # Move's from-square must be on the back rank (otherwise
            # clearing it isn't possible).
            if chess.square_rank(move.from_square) == back_rank:
                after = board_before.copy()
                after.push(move)
                rooks_before = [
                    sq for sq in board_before.pieces(chess.ROOK, mover_color)
                    if chess.square_rank(sq) == back_rank
                ]
                rooks_after = [
                    sq for sq in after.pieces(chess.ROOK, mover_color)
                    if chess.square_rank(sq) == back_rank
                ]
                # Need exactly 2 rooks on the back rank both before and
                # after — moving one of the rooks itself breaks the
                # connection rather than enabling it.
                if len(rooks_before) == 2 and len(rooks_after) == 2 and rooks_before == rooks_after:
                    lo, hi = sorted(rooks_before)
                    files_between = range(
                        chess.square_file(lo) + 1, chess.square_file(hi)
                    )
                    def _any_user_piece_between(b):
                        for f in files_between:
                            sq = chess.square(f, back_rank)
                            p = b.piece_at(sq)
                            if p is not None and p.color == mover_color:
                                return True
                        return False
                    if _any_user_piece_between(board_before) and not _any_user_piece_between(after):
                        caption_facts["good_move_reason"] = "connects_rooks"
                        return
    except Exception:
        pass

    # 7) Development in the opening — a minor piece leaving its back rank.
    # Falls through here only when the controls-key-squares branch above
    # didn't produce a 2+-key-square hit, so develop stays as the generic
    # fallback for opening minor-piece moves.
    if phase == "opening" and moved.piece_type in (chess.KNIGHT, chess.BISHOP):
        back_rank = 0 if mover_color == chess.WHITE else 7
        if (chess.square_rank(move.from_square) == back_rank
                and chess.square_rank(move.to_square) != back_rank):
            # Routine develop captions get a board-verified specific (Parth's
            # terse "Slightly Better" bucket), in priority order:
            #   develop_complete  — no own minor left home (development finished)
            #   develop_eyes      — the piece newly aims at an enemy minor/major
            #   develop_castle_ready — the move makes castling legal (was not)
            #   develop           — generic fallback
            # All board-accurate, never a generic plan-guess. 2026-06-23.
            try:
                _post = board_before.copy(); _post.push(move)
                _start = ({chess.B1, chess.G1, chess.C1, chess.F1}
                          if mover_color == chess.WHITE
                          else {chess.B8, chess.G8, chess.C8, chess.F8})
                _home_minor = any(
                    (p := _post.piece_at(sq)) and p.color == mover_color
                    and p.piece_type in (chess.KNIGHT, chess.BISHOP)
                    for sq in _start)
                if not _home_minor:
                    # gold overclaimed this on 6.Nc6 (f8 bishop still home) and lost
                    # a Parth point — we only say it when it's literally true.
                    caption_facts["good_move_reason"] = "develop_complete"
                    return
                # Newly aims at an enemy NON-pawn piece (a real target)?
                _enemy = not mover_color
                _targets = []
                for _s in _post.attacks(move.to_square):
                    _p = _post.piece_at(_s)
                    if _p and _p.color == _enemy and _p.piece_type != chess.PAWN:
                        _targets.append((_s, _p.piece_type))
                if _targets:
                    _pval = {chess.QUEEN: 9, chess.ROOK: 5, chess.BISHOP: 3, chess.KNIGHT: 3}
                    _targets.sort(key=lambda x: -_pval.get(x[1], 0))
                    caption_facts["good_move_eyes_piece"] = chess.piece_name(_targets[0][1])
                    caption_facts["good_move_eyes_square"] = chess.square_name(_targets[0][0])
                    caption_facts["good_move_reason"] = "develop_eyes"
                    return
                # Did this move make castling legal when it wasn't before?
                _pre = any(board_before.is_castling(m) for m in board_before.legal_moves)
                _aft_board = _post.copy(); _aft_board.turn = mover_color
                _aft = any(_aft_board.is_castling(m) for m in _aft_board.legal_moves)
                caption_facts["good_move_reason"] = (
                    "develop_castle_ready" if (_aft and not _pre) else "develop")
            except Exception:
                caption_facts["good_move_reason"] = "develop"
            return

    # 12) ATTACKS — a near-best QUIET move (non-capture) that creates a NEW
    #     attack on an enemy piece worth pressuring (knight or better). Fills
    #     the gap the develop cascade misses: pawn pushes (a4 hitting a bishop
    #     on b5), rook/queen shifts, any-phase threats. Reaches here only when
    #     no earlier branch fired (purely additive — converts a silent good
    #     move into a teachable one). VERIFIED by construction, then re-checked
    #     (belt-and-suspenders): only set when board_after literally attacks an
    #     enemy piece on that square. Behind VERIFIED_CAPTIONS (default off) for
    #     measured rollout. 2026-07-08 — docs/caption_production_rollout_scope.md
    if _VERIFIED_CAPTIONS and not caption_facts.get("good_move_reason"):
        try:
            if not board_before.is_capture(move):
                _post2 = board_before.copy()
                _post2.push(move)
                _enemy2 = not mover_color
                _pval2 = {chess.QUEEN: 9, chess.ROOK: 5, chess.BISHOP: 3, chess.KNIGHT: 3}
                _before_atk = set(board_before.attacks(move.from_square))
                _best2 = None
                for _s in _post2.attacks(move.to_square):
                    _p = _post2.piece_at(_s)
                    if (_p and _p.color == _enemy2 and _p.piece_type in _pval2
                            and _s not in _before_atk):
                        if (_best2 is None
                                or _pval2[_p.piece_type] > _pval2[_post2.piece_at(_best2).piece_type]):
                            _best2 = _s
                if _best2 is not None:
                    _pp = _post2.piece_at(_best2)
                    # Independent re-verify of the exact claim we will render.
                    if (_pp and _pp.color == _enemy2
                            and _post2.is_attacked_by(mover_color, _best2)):
                        caption_facts["good_move_reason"] = "attacks"
                        caption_facts["good_move_attacks_piece"] = chess.piece_name(_pp.piece_type)
                        caption_facts["good_move_attacks_square"] = chess.square_name(_best2)
        except Exception:
            pass
    return


def inject_socratic_user_facts(
    caption_facts: Dict[str, Any],
    *,
    board_before: chess.Board,
    move: chess.Move,
    user_color: str,
    cp_loss: int,
    pv_after_played: Optional[List[str]],
    move_history_san: Optional[List[str]],
    user_rating: int,
    socratic_context: Optional[Dict[str, Any]],
    allow_fresh_engine_verification: bool = True,
) -> None:
    """Stamp the deterministic facts the central layer needs to produce
    the PWC socratic_question / socratic_hint / narrative / focus_plan
    payload — the structured shape that smart_coaching.generate_smart_
    user_feedback produces today via an LLM call.

    Mohit 2026-05-27: "use same direction" — same migration pattern
    as the coach-move surface (PR-1 through PR-5, commits c226d142 →
    abbd7f88). See [[one-source-of-truth-for-coaching]].

    No-op when socratic_context is None OR severity is not in
    ("mistake", "blunder"). Otherwise applies the three pre-routing
    gates from smart_coaching lines 105-160:

      Gate A: cp_loss < 80 → suppress (too small for "stronger move"
              framing — Parth bugs fb_3c558315d3c7 family).
      Gate B: user's move addresses an immediate forcing threat
              (tactical_safety.user_move_addresses_threat).
      Gate C: position is in known opening theory
              (decryption_voice.opening_book.recognize_opening_from_history).

    When ANY gate fires, the helper sets socratic_should_suppress=True
    and does NOT stamp socratic_is_active. The R18 trigger gates on
    socratic_is_active so suppression = no narration. Matches the
    smart_coaching "return None" behaviour exactly.

    When NO gate fires:
      - socratic_is_active: True (R18 trigger flag)
      - socratic_severity: "mistake" | "blunder"
      - socratic_fundamental_violated: pass-through label
      - socratic_coach_intent: pass-through label
      - socratic_phase: pass-through opening/middlegame/endgame
      - socratic_user_rating: pass-through
      - socratic_problem_facts: list of human-readable problem phrases
        (one per fundamental_violated category)
      - socratic_hanging_piece + socratic_hanging_square: when
        fundamental_violated == "hanging_pieces" and a hanging piece
        is found on the post-move board
      - socratic_recovery_facts: list of 1-3 rating-aware phrases
        derived from pv_after_played themes (castle/capture/develop)
      - socratic_opponent_threat_type: "fork" | "mate" | "capture"
        when severity=="blunder" and post-move position exposes a
        concrete threat from move_comparison._find_opponent_threats.
      - socratic_opponent_threat_text: the raw threat phrase
      - socratic_pv_themes: dict {castle, capture, develop, defend}
      - socratic_pv_capture_target: piece-name of the first capture
        target in pv_after_played, if any.

    Pure function. Mutates caption_facts in place. Best-effort gates —
    if a gate detector crashes, the gate is skipped (defensive).
    """
    if socratic_context is None:
        return

    severity = (socratic_context.get("severity") or "").strip().lower()
    if severity not in ("mistake", "blunder"):
        return

    # ─── PRE-ROUTING GATES (mirror smart_coaching 105-160) ────────
    suppress = False
    suppress_reason = ""

    # Gate A: cp_loss too small for "stronger move" framing.
    if cp_loss is not None and cp_loss < 80:
        suppress = True
        suppress_reason = f"cp_loss={cp_loss} below 'stronger move' threshold"

    # Gate B: user's move addresses an immediate forcing threat.
    if not suppress:
        try:
            from services.tactical_safety import user_move_addresses_threat
            if user_move_addresses_threat(board_before, move):
                suppress = True
                suppress_reason = "user move addresses an attacked own piece"
        except Exception:
            pass  # gate detector unavailable; skip

    # Gate C: position is in known opening theory.
    if not suppress and move_history_san is not None:
        try:
            from services.decryption_voice.opening_book import (
                recognize_opening_from_history,
            )
            move_san_check = board_before.san(move)
            full_history = list(move_history_san) + [move_san_check]
            if recognize_opening_from_history(full_history):
                suppress = True
                suppress_reason = "move is part of known opening theory"
        except Exception:
            pass  # gate detector unavailable; skip

    if suppress:
        caption_facts["socratic_should_suppress"] = True
        caption_facts["socratic_suppress_reason"] = suppress_reason
        return

    # ─── PROCEED — stamp facts for R18 rendering ─────────────────
    caption_facts["socratic_is_active"] = True
    caption_facts["socratic_severity"] = severity
    fundamental = socratic_context.get("fundamental_violated") or None
    caption_facts["socratic_fundamental_violated"] = fundamental
    caption_facts["socratic_coach_intent"] = socratic_context.get("coach_intent") or None
    caption_facts["socratic_phase"] = socratic_context.get("phase") or "middlegame"
    caption_facts["socratic_user_rating"] = int(user_rating or 1200)

    # Build problem_facts based on fundamental_violated.
    #
    # These are user-facing: R18 narratives used to embed them via
    # {socratic_problem_facts_joined}. They were inherited from
    # smart_coaching as notes written ABOUT the student in the third
    # person, and the only variants that ever fired did not use the
    # joined field, so nobody saw it. Wiring cognitive_gap into variant
    # selection made those variants fire and produced "Your king position
    # got weaker. Student's king is in danger" -- the internal note,
    # shown to the player, restating the sentence before it. The
    # narratives no longer embed the joined string (every one of the
    # seven simply repeated itself) and these are written in the voice we
    # actually speak in, so a future variant that does embed them is safe.
    problem_facts: List[str] = []
    hanging_piece_name: Optional[str] = None
    hanging_square_name: Optional[str] = None

    if fundamental == "check_opponents_move":
        problem_facts.append("you did not answer the threat their last move made")
    elif fundamental == "hanging_pieces":
        # Look for the user's hanging piece on the POST-move board.
        try:
            user_color_bool = chess.WHITE if user_color == "white" else chess.BLACK
            post = board_before.copy()
            post.push(move)
            for sq in chess.SQUARES:
                p = post.piece_at(sq)
                if (p and p.color == user_color_bool
                        and p.piece_type not in (chess.KING, chess.PAWN)):
                    attackers = list(post.attackers(not user_color_bool, sq))
                    defenders = list(post.attackers(user_color_bool, sq))
                    if attackers and not defenders:
                        hanging_piece_name = chess.piece_name(p.piece_type)
                        hanging_square_name = chess.square_name(sq)
                        problem_facts.append(
                            f"your {hanging_piece_name} on "
                            f"{hanging_square_name} is attacked and nothing "
                            f"defends it"
                        )
                        break
        except Exception:
            pass
        if not problem_facts:
            problem_facts.append("you left a piece undefended")
    elif fundamental == "calculate":
        problem_facts.append("you did not work out their reply")
    elif fundamental == "king_safety":
        problem_facts.append("your king is in danger")
    elif fundamental == "development":
        problem_facts.append("you moved a piece that was already out instead of bringing a new one into the game")
    elif fundamental == "center_control":
        problem_facts.append("you gave up control of the middle squares")
    elif fundamental == "have_a_plan":
        problem_facts.append("this move does not do a job")

    # Coach intent context (when set by the v2 selector).
    coach_intent = caption_facts["socratic_coach_intent"]
    if coach_intent:
        intent_map = {
            "hanging_piece_punishment": "the coach set this up to see whether you would spot the loose piece",
            "fork_opportunity": "the coach set up a double attack for you to deal with",
            "threat_awareness": "the coach made a threat for you to notice",
        }
        if coach_intent in intent_map:
            problem_facts.append(intent_map[coach_intent])

    # If upstream labeled the fundamental "hanging_pieces" but no piece is
    # actually hanging on the post-move board (e.g. an endgame conversion
    # blunder mislabeled, like 52.g7 in the kiandraa10 R+P endgame), downgrade
    # it so R18 variant selection falls to the generic branch instead of a
    # hanging-piece variant that would reference the now-None piece/square.
    if fundamental == "hanging_pieces" and hanging_piece_name is None:
        # Nothing is actually hanging, so the hanging variants cannot speak --
        # they would reference a piece and square that are None. Rather than
        # dropping to the generic variant, ask the analyser what it decided was
        # wrong with this move. Measured over 400 games, 53.4% of the moves
        # that reach this surface carry a gap we can map; almost all of them
        # were arriving here and being thrown away.
        _gap_fallback = GAP_TO_FUNDAMENTAL.get(
            str(socratic_context.get("cognitive_gap") or "").strip().lower()
        )
        if _gap_fallback == "hanging_pieces":
            # The gap agrees with the label the board just refuted. Trust the
            # board.
            _gap_fallback = None
        caption_facts["socratic_fundamental_violated"] = _gap_fallback
        fundamental = _gap_fallback
        # Rebuild the evidence for whatever we landed on; the hanging-piece
        # attempt left either nothing or a generic "you left a piece
        # undefended" that no longer matches the variant about to render.
        problem_facts = []
        if fundamental == "calculate":
            problem_facts.append("you did not work out their reply")
        elif fundamental == "king_safety":
            problem_facts.append("your king is in danger")

    caption_facts["socratic_problem_facts"] = problem_facts
    caption_facts["socratic_hanging_piece"] = hanging_piece_name
    caption_facts["socratic_hanging_square"] = hanging_square_name

    # Recovery plan from PV themes (mirrors smart_coaching 215-298).
    recovery_facts: List[str] = []
    pv_themes = {"castle": False, "capture": False, "develop": False, "defend": False}
    capture_target: Optional[str] = None
    if pv_after_played and len(pv_after_played) >= 2:
        try:
            post = board_before.copy()
            post.push(move)
            sim = post.copy()
            user_color_bool = chess.WHITE if user_color == "white" else chess.BLACK
            for pv_move_san in pv_after_played[:4]:
                try:
                    pv_move = sim.parse_san(pv_move_san)
                    piece = sim.piece_at(pv_move.from_square)
                    is_user_move = (sim.turn == user_color_bool)
                    if is_user_move and piece:
                        if sim.is_castling(pv_move):
                            pv_themes["castle"] = True
                        elif sim.is_capture(pv_move):
                            pv_themes["capture"] = True
                            cap_piece = sim.piece_at(pv_move.to_square)
                            if cap_piece:
                                capture_target = chess.piece_name(cap_piece.piece_type)
                        elif piece.piece_type in (chess.KNIGHT, chess.BISHOP):
                            back_rank = 0 if piece.color == chess.WHITE else 7
                            if chess.square_rank(pv_move.from_square) == back_rank:
                                pv_themes["develop"] = True
                    sim.push(pv_move)
                except Exception:
                    break
        except Exception:
            pass

        # Rating-aware recovery phrasing (matches smart_coaching 250-278).
        if user_rating < 1000:
            if pv_themes["capture"]:
                recovery_facts.append("Look for pieces you can take safely")
            elif pv_themes["castle"]:
                recovery_facts.append("Your king needs to be safe first")
            elif pv_themes["develop"]:
                recovery_facts.append("Bring your pieces into the game")
            else:
                recovery_facts.append("Take a breath and look at the whole board")
        elif user_rating < 1400:
            if pv_themes["capture"] and capture_target:
                recovery_facts.append(f"There's a {capture_target} you can win back")
            if pv_themes["castle"]:
                recovery_facts.append("Get your king safe")
            if pv_themes["develop"]:
                recovery_facts.append("Finish developing your pieces")
            if not recovery_facts:
                recovery_facts.append("Think about what your pieces need right now")
        else:
            if pv_themes["capture"]:
                recovery_facts.append("Can you find a way to win material back?")
            if pv_themes["castle"]:
                recovery_facts.append("Think about king safety")
            if not recovery_facts:
                recovery_facts.append("Calculate the next 2-3 moves carefully")

    # Fallback when no PV: basic position checks (smart_coaching 280-298).
    if not recovery_facts:
        try:
            user_color_bool = chess.WHITE if user_color == "white" else chess.BLACK
            post = board_before.copy()
            post.push(move)
            king_sq = post.king(user_color_bool)
            if king_sq is not None:
                back_rank = 0 if user_color_bool == chess.WHITE else 7
                if (chess.square_rank(king_sq) == back_rank
                        and chess.square_file(king_sq) == 4):
                    recovery_facts.append("Get your king safe — castle")
                undeveloped = 0
                for sq in chess.SQUARES:
                    p = post.piece_at(sq)
                    if (p and p.color == user_color_bool
                            and p.piece_type in (chess.KNIGHT, chess.BISHOP)):
                        if chess.square_rank(sq) == back_rank:
                            undeveloped += 1
                if undeveloped >= 2:
                    recovery_facts.append(
                        f"Develop your {undeveloped} pieces still on the back row"
                    )
        except Exception:
            pass

    caption_facts["socratic_recovery_facts"] = recovery_facts
    caption_facts["socratic_pv_themes"] = pv_themes
    caption_facts["socratic_pv_capture_target"] = capture_target

    # Opponent-threat detection for blunders (mirrors smart_coaching 299-333).
    opp_threat_type: Optional[str] = None
    opp_threat_text: str = ""
    if severity == "blunder":
        try:
            # Stockfish is the truth table. The opponent's answer to this move
            # is pv_after_played[0], chosen at depth 18 during analysis; the
            # detector only names its shape. The old path enumerated every
            # legal opponent move, guessed which looked dangerous, and ran a
            # depth-10 search per guess to check -- 47 minutes to re-render one
            # 42-move game, to re-derive something already stored.
            # Mohit 2026-10-07: "detectors can't really find anything that
            # engine top moves can't, stockfish is the truth table, pens down."
            from services.move_comparison import threat_from_engine_reply
            post = board_before.copy()
            post.push(move)
            user_color_bool = chess.WHITE if user_color == "white" else chess.BLACK
            _reply = (list(pv_after_played or ()) or [None])[0]
            opp_threat_type, opp_threat_text = threat_from_engine_reply(
                post, _reply, not user_color_bool,
            )
        except Exception:
            pass
    caption_facts["socratic_opponent_threat_type"] = opp_threat_type
    caption_facts["socratic_opponent_threat_text"] = opp_threat_text


_R17_TEMPLATE: Optional[Dict[str, Any]] = None


def _load_r17_template() -> Dict[str, Any]:
    """Lazy-load R17_coach_move.json, cached process-wide. Returns the
    parsed dict, or empty {} when file missing / invalid (defensive)."""
    global _R17_TEMPLATE
    if _R17_TEMPLATE is not None:
        return _R17_TEMPLATE
    import json
    import os
    # caption_templates.py uses /app/backend/data/captions in container
    # and resolves the path via CAPTIONS_DIR; reuse that path semantics.
    _path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "data", "captions", "R17_coach_move.json",
    )
    try:
        with open(_path, encoding="utf-8") as f:
            _R17_TEMPLATE = json.load(f)
    except Exception as exc:
        logger.warning(f"[caption_pipeline] R17 load failed: {exc}; coach-narration disabled")
        _R17_TEMPLATE = {}
    return _R17_TEMPLATE


def _compute_r17_derived_facts(caption_facts: Dict[str, Any]) -> None:
    """R17 select_variant predicates read a few computed fields that
    aren't in the base facts dict — derive them in-place so the
    predicate matcher sees them. Pure helper, mutates caption_facts."""
    # coach_attack_first_target_* — peel the first entry off the
    # coach_attack_targets list (set by inject_coach_move_facts).
    targets = caption_facts.get("coach_attack_targets") or []
    if targets and isinstance(targets, list) and isinstance(targets[0], dict):
        first = targets[0]
        caption_facts["coach_attack_first_target_piece"] = first.get("piece")
        caption_facts["coach_attack_first_target_square"] = first.get("square")
        caption_facts["coach_attack_first_target_undefended"] = (
            (first.get("defender_count") or 0) == 0
        )
    # coach_v2_sub_* — flatten select keys from the v2 sub_scores dict
    # so the predicate matcher (which expects flat keys) can read them.
    sub = caption_facts.get("coach_v2_sub_scores") or {}
    if isinstance(sub, dict):
        caption_facts["coach_v2_sub_attacks_undefended"] = sub.get("attacks_undefended", 0) or 0
        caption_facts["coach_v2_sub_capture_punishment"] = sub.get("capture_punishment", 0) or 0
        caption_facts["coach_v2_sub_checks"] = sub.get("checks", 0) or 0
        caption_facts["coach_v2_sub_undefended"] = sub.get("undefended", 0) or 0

    # Opening move-type signal: a central pawn push (pawn to a c-f file, rank
    # 4-5) in the opening is "controlling the center", not "quiet repositioning".
    # Lets opening coach moves WITHOUT a v2 teaching intent get phase-appropriate
    # narration instead of the generic terminal. (Mohit 2026-06-08: the coach's
    # e5 was mislabelled "improving the piece's position".)
    mpt = caption_facts.get("moving_piece_type")
    tsq = caption_facts.get("target_square") or ""
    caption_facts["coach_pawn_central"] = bool(
        mpt == "pawn" and caption_facts.get("phase") == "opening"
        and len(tsq) == 2 and tsq[0] in "cdef" and tsq[1] in "45"
    )


def _format_r17_field(template_str: str, facts: Dict[str, Any]) -> str:
    """Format an R17 template string with caption_facts. Tolerates
    missing keys — returns the unformatted string rather than raising
    KeyError so a partial fact dict doesn't crash the whole render.
    Mirrors the leniency of caption_templates.render_template."""
    if not template_str:
        return ""
    try:
        # Build a defaulted lookup so missing keys render as empty.
        class _SafeDict(dict):
            def __missing__(self, key):
                return ""
        return template_str.format_map(_SafeDict(facts))
    except Exception:
        return template_str


def populate_coach_extras(caption_facts: Dict[str, Any]) -> Optional["CoachExtras"]:
    """Render the R17_coach_move template into a CoachExtras instance.

    Gate: returns None when coach_move_is_active is not True (i.e., the
    caller did not pass coach_move_context to build_move_teaching_
    decision). Also returns None when the R17 file failed to load.

    Variant selection uses the same evaluate_when predicate the rest
    of the JSON-driven rule engine uses (caption_templates.py).
    Builds threats[] from coach_attack_targets, opponent_opportunity
    from student_can_exploit. v2_intent / v2_label come straight from
    coach_move_context via the facts dict.
    """
    if not caption_facts.get("coach_move_is_active"):
        return None

    cfg = _load_r17_template()
    if not cfg:
        return None

    # Mutate caption_facts in place with derived predicate inputs. Safe
    # because caption_facts is already a working copy from build_move_
    # teaching_decision (V5 service builds a fresh dict per move).
    _compute_r17_derived_facts(caption_facts)

    # Variant selection — reuse the JSON predicate engine.
    try:
        from services.caption_templates import select_first_match
    except Exception:
        logger.exception("[caption_pipeline] caption_templates import failed; R17 disabled")
        return None

    rules = cfg.get("select_variant") or []
    match = select_first_match(rules, caption_facts)
    variant_name = (match or {}).get("variant") if match else None
    if not variant_name:
        # Fallback ordering: explicit terminal {"variant": "coach_quiet_repositioning"}
        # in select_variant should always catch, but guard defensively.
        variant_name = "coach_quiet_repositioning"

    variant_body = (cfg.get("variants") or {}).get(variant_name) or {}
    if not isinstance(variant_body, dict):
        # Schema violation — log and bail.
        logger.warning(
            f"[caption_pipeline] R17 variant {variant_name!r} is not a dict; "
            f"check R17_coach_move.json schema"
        )
        return None

    # Render the four narrative fields.
    explanation = _format_r17_field(variant_body.get("explanation", ""), caption_facts)
    plan = _format_r17_field(variant_body.get("plan", ""), caption_facts)
    teaching_point = _format_r17_field(variant_body.get("teaching_point", ""), caption_facts)
    hint_for_user = _format_r17_field(variant_body.get("hint_for_user", ""), caption_facts)

    # Build threats[] from coach_attack_targets — concrete, grounded
    # claims about what the coach now attacks. Skip targets with zero
    # attacker_count (shouldn't happen but defensive).
    threats: List[str] = []
    for target in caption_facts.get("coach_attack_targets") or []:
        if not isinstance(target, dict):
            continue
        piece = target.get("piece")
        square = target.get("square")
        if not piece or not square:
            continue
        if (target.get("defender_count") or 0) == 0:
            threats.append(f"Attacks your {piece} on {square} (undefended)")
        else:
            threats.append(f"Attacks your {piece} on {square}")

    # opponent_opportunity — DISABLED 2026-06-26 (Coach Conductor LAW 1: state,
    # never ask / never spoil). This fed the frontend "Can you see it?" callout —
    # which is either a quiz ("can you see it?") or a spoiler ("you can win the
    # knight on d4"). Both pre-empt the player's own move. The coach lets the
    # player play, then catches a MISS after the move. Kept None so the field
    # stays in the shape; the detection still runs for the post-move thread.
    # docs/pwc_coach_conductor_scope.md.
    opponent_opportunity: Optional[Dict[str, Any]] = None

    return CoachExtras(
        move_san=caption_facts.get("played_san") or "",
        explanation=explanation,
        plan=plan,
        threats=threats,
        teaching_point=teaching_point,
        hint_for_user=hint_for_user,
        opponent_opportunity=opponent_opportunity,
        v2_intent=caption_facts.get("coach_intent"),
        v2_label=caption_facts.get("coach_v2_label"),
    )


_R18_TEMPLATE: Optional[Dict[str, Any]] = None


def _load_r18_template() -> Dict[str, Any]:
    """Lazy-load R18_socratic_user_mistake.json, cached process-wide.
    Returns the parsed dict, or empty {} when file missing / invalid."""
    global _R18_TEMPLATE
    if _R18_TEMPLATE is not None:
        return _R18_TEMPLATE
    import json
    import os
    _path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "data", "captions", "R18_socratic_user_mistake.json",
    )
    try:
        with open(_path, encoding="utf-8") as f:
            _R18_TEMPLATE = json.load(f)
    except Exception as exc:
        logger.warning(f"[caption_pipeline] R18 load failed: {exc}; socratic disabled")
        _R18_TEMPLATE = {}
    return _R18_TEMPLATE


def _compute_r18_derived_facts(caption_facts: Dict[str, Any]) -> None:
    """R18 variant templates reference two joined-string fields that
    aren't directly in the base facts dict — derive them here so the
    template renderer's format_map sees them. Pure helper, mutates
    caption_facts in place.

    The list-to-string join is a defensive separation: variants embed
    the COMPOSED text directly via {socratic_problem_facts_joined},
    avoiding any need for list-rendering inside the JSON template.
    """
    problem_facts = caption_facts.get("socratic_problem_facts") or []
    if isinstance(problem_facts, list):
        caption_facts["socratic_problem_facts_joined"] = "; ".join(
            str(p) for p in problem_facts if p
        )
    else:
        caption_facts["socratic_problem_facts_joined"] = ""

    recovery_facts = caption_facts.get("socratic_recovery_facts") or []
    if isinstance(recovery_facts, list) and recovery_facts:
        # Cap at 3 per smart_coaching's slicing semantics. The plan templates
        # append this to a finished sentence, so it needs to end like one --
        # plans were shipping as "... Get your king safe - castle".
        _joined = "; ".join(str(p) for p in recovery_facts[:3] if p).strip()
        if _joined and _joined[-1] not in ".!?":
            _joined += "."
        caption_facts["socratic_recovery_facts_joined"] = _joined
    else:
        caption_facts["socratic_recovery_facts_joined"] = ""


def _format_r18_field(template_str: str, facts: Dict[str, Any]) -> str:
    """Format an R18 template string. Tolerates missing keys (matches
    _format_r17_field behaviour) and trims trailing whitespace +
    semicolons that arise when a joined-list slot was empty."""
    if not template_str:
        return ""
    try:
        class _SafeDict(dict):
            def __missing__(self, key):
                return ""
            def __getitem__(self, key):
                # A present-but-None fact must render as "" — never the literal
                # string "None" (the kiandraa10 endgame leak: an R18 hanging
                # variant referenced {socratic_hanging_piece}/{square} that were
                # None → "Your None on None is now undefended"). 2026-06-22.
                try:
                    v = dict.__getitem__(self, key)
                except KeyError:
                    return ""
                return "" if v is None else v
        out = template_str.format_map(_SafeDict(facts))
        # Clean up dangling joiners when a placeholder rendered empty.
        # e.g. "Step one is mate. Address it first. " → strip.
        # Or "...{recovery}." when recovery=="" → trim the trailing dot
        # the joiner left.
        out = out.replace("  ", " ").rstrip()
        # Drop trailing semicolons + spaces from join slot exhaustion.
        while out.endswith((";", " ", ".")) and out.endswith(" ."):
            out = out[:-2].rstrip()
        return out
    except Exception:
        return template_str


def populate_socratic_extras(caption_facts: Dict[str, Any]) -> Optional["SocraticExtras"]:
    """Render the R18_socratic_user_mistake template into a
    SocraticExtras instance.

    Gate: returns None when socratic_is_active is not True (i.e., the
    caller did not pass socratic_context, severity wasn't a
    mistake/blunder, or one of the three pre-routing suppression gates
    fired). Mirrors the "return None" semantics of smart_coaching.
    generate_smart_user_feedback exactly.

    Variant selection uses the same evaluate_when predicate the rest
    of the JSON-driven rule engine uses (caption_templates.select_
    first_match). Builds the four narrative fields (narrative, plan,
    question, hint) from the matched variant's template strings.

    Per [[one-source-of-truth-for-coaching]] this is the deterministic
    replacement for the LLM call in generate_smart_user_feedback.
    """
    if not caption_facts.get("socratic_is_active"):
        return None

    cfg = _load_r18_template()
    if not cfg:
        return None

    # Derive the joined fields that variant templates reference.
    _compute_r18_derived_facts(caption_facts)

    try:
        from services.caption_templates import select_first_match
    except Exception:
        logger.exception("[caption_pipeline] caption_templates import failed; R18 disabled")
        return None

    rules = cfg.get("select_variant") or []
    match = select_first_match(rules, caption_facts)
    variant_name = (match or {}).get("variant") if match else None
    if not variant_name:
        # All R18 select_variant branches have terminal generic catchers
        # (blunder_generic / mistake_generic). If we land here, something
        # structurally surprising happened — pick the safest generic.
        variant_name = (
            "blunder_generic"
            if caption_facts.get("socratic_severity") == "blunder"
            else "mistake_generic"
        )

    variant_body = (cfg.get("variants") or {}).get(variant_name) or {}
    if not isinstance(variant_body, dict):
        logger.warning(
            f"[caption_pipeline] R18 variant {variant_name!r} is not a dict; "
            f"check R18_socratic_user_mistake.json schema"
        )
        return None

    return SocraticExtras(
        narrative=_format_r18_field(variant_body.get("narrative", ""), caption_facts),
        plan=_format_r18_field(variant_body.get("plan", ""), caption_facts),
        question=_format_r18_field(variant_body.get("question", ""), caption_facts),
        hint=_format_r18_field(variant_body.get("hint", ""), caption_facts),
    )


def inject_opening_context_facts(
    caption_facts: Dict[str, Any],
    *,
    board: chess.Board,
    move: chess.Move,
    move_san: str,
    move_index: int,
    phase: str,
    eco_code: Optional[str],
    opening_name: Optional[str],
    user_color: str,
    prev_move_san: Optional[str],
    move_history_san: Optional[List[str]] = None,
) -> None:
    """A4: opening intro (v74) + opening theory lookup (v88).

    Mohit "go for all" 2026-05-26 (auto-propagation arc). Extracted
    verbatim from game_decryption_v5_service.py lines 3369-3470.

    Gate: move_index < 6 AND phase == "opening"

    What this does (when gate opens):
      - services/opening_intro.py → opening_intro_name + opening_intro_idea
      - v88 opening_theory_lookup against the POST-move FEN:
        if matched, sets opening_theory_name / _variation /
        _key_decision / _match_quality + per-move teaching
        (idea / why_good / why_bad / consequence / learning) +
        top_move_san / top_move_idea fallback

    MUTATES caption_facts in place.
    """
    if not (move_index < 6 and phase == "opening"):
        return

    # Opening name + idea, read off the position (services/opening_intro.py). A
    # name needs the exact move order; any other sentence is true on this board.
    # On a move the engine faulted only a name may speak, so a plain "brings a
    # knight out" can never replace what the card has to say about the mistake.
    try:
        from services.opening_intro import opening_intro
        _intro = opening_intro(board, move, move_san, move_history_san)
        if _intro:
            _in_name = _intro.get("name")
            _in_idea = _intro.get("idea")
            _loss = int(caption_facts.get("mover_cp_loss")
                        or caption_facts.get("cp_loss") or 0)
            if _in_name:
                caption_facts["opening_intro_name"] = _in_name
            if _in_idea and (_in_name or _loss < 50):
                caption_facts["opening_intro_idea"] = _in_idea
    except Exception:
        pass

    # v88 — opening_theory_tree lookup against post-move FEN.
    try:
        from services.opening_theory_lookup import (
            match_position as _otl_match,
            classify_played_move as _otl_classify,
            top_best_move as _otl_top_best,
        )
        _otl_after_board = board.copy()
        _otl_after_board.push(move)
        _theory = _otl_match(_otl_after_board.fen())
        if _theory:
            caption_facts["opening_theory_name"] = _theory.get("opening_name")
            caption_facts["opening_theory_variation"] = _theory.get("variation_name")
            caption_facts["opening_theory_key_decision"] = _theory.get("key_decision")
            _q = _otl_classify(_theory, move_san)
            caption_facts["opening_theory_match_quality"] = _q
            if _q == "best":
                _entry = (_theory.get("best_moves") or {}).get(move_san) or {}
                caption_facts["opening_theory_played_idea"] = _entry.get("idea")
                caption_facts["opening_theory_played_why_good"] = _entry.get("why_good")
            elif _q == "mistake":
                _entry = (_theory.get("mistake_moves") or {}).get(move_san) or {}
                caption_facts["opening_theory_played_why_bad"] = _entry.get("why_bad")
                caption_facts["opening_theory_played_consequence"] = _entry.get("consequence")
                caption_facts["opening_theory_played_learning"] = _entry.get("learning")
            _top = _otl_top_best(_theory)
            if _top:
                _top_san, _top_info = _top
                caption_facts["opening_theory_top_move_san"] = _top_san
                caption_facts["opening_theory_top_move_idea"] = _top_info.get("idea")
    except Exception:
        pass


def update_trap_recognition_state(
    *,
    played_san_so_far: List[str],
    move_san: str,
    is_user: bool,
    user_color: str,
    full_move_number: Optional[int],
    active_trap: Optional[Dict[str, Any]],
    active_trap_setup_completed_by_user: bool,
    active_trap_step_cursor: int,
) -> Tuple[
    Optional[Dict[str, Any]],  # trap_record (for content promotion)
    Optional[Dict[str, Any]],  # new active_trap
    bool,                       # new active_trap_setup_completed_by_user
    int,                        # new active_trap_step_cursor
]:
    """A5: trap recognition state machine (v69/v89 trap-line tracking).

    Mohit "go for all" 2026-05-26 (auto-propagation arc). Extracted
    verbatim from game_decryption_v5_service.py lines 3909-3989.

    State machine across game moves:
      - If active_trap is None: call detect_trap_setup() on the full
        played_san history. If a setup completes, set active_trap to
        the matched trap, return trap_record with step_label='setup_completed'.
      - If active_trap is set: call match_trap_line_step() with the
        current step_cursor. If the played move matches, advance the
        cursor and return trap_record with step_label='victim_falls'
        (even step) or 'trap_player_punishes' (odd step). When the
        cursor reaches end-of-line, clear active_trap. If the move
        deviates, clear active_trap.

    v89 plumbing: trap_record includes trap_color + user_is_victim
    derived from user_color vs trap.trap_color (opposite = victim).
    Used by R_PROMOTED_trap_setup variants to flip the warning
    framing ("watch out — Damiano Punishment territory; white plays
    Nxe5 next") when the user is on the victim side.

    Returns a 4-tuple:
      (trap_record, active_trap_after, active_trap_setup_completed_by_user_after,
       active_trap_step_cursor_after)

    The caller must update the same three state variables from the
    return values for the NEXT move to see the updated state. PWC
    callers will persist them on coach_sessions.

    The caller is responsible for appending move_san to
    played_san_so_far BEFORE calling — this matches V5 service's
    ordering and lets the detector see the full prefix including
    this move.
    """
    # Lazy import to avoid hot import on every call when no traps are
    # configured.
    try:
        from services.trap_recognition import detect_trap_setup, match_trap_line_step, trap_lesson
    except Exception:
        return (None, active_trap, active_trap_setup_completed_by_user, active_trap_step_cursor)

    if detect_trap_setup is None or match_trap_line_step is None:
        return (None, active_trap, active_trap_setup_completed_by_user, active_trap_step_cursor)

    trap_record: Optional[Dict[str, Any]] = None
    try:
        if active_trap is None:
            hit = detect_trap_setup(played_san_so_far)
            if hit:
                active_trap = hit
                active_trap_setup_completed_by_user = bool(is_user)
                active_trap_step_cursor = 0
                # v89: user_is_victim derivation.
                _hit_trap_color = (hit.get("trap_color") or "").lower()
                _user_is_victim = bool(
                    _hit_trap_color
                    and (user_color or "").lower() != _hit_trap_color
                )
                trap_record = {
                    "name": hit["name"],
                    "family": hit["family"],
                    "description": hit["description"],
                    "step": 0,
                    "step_label": "setup_completed",
                    "completed_by_user": active_trap_setup_completed_by_user,
                    "this_move_by_user": bool(is_user),
                    "next_expected_move": hit["trap_line"][0] if hit["trap_line"] else None,
                    # The way out of the trap can begin with the same move.
                    "next_move_is_the_defense": (
                        (hit.get("trap_line") or [None])[:1]
                        == (hit.get("defense_line") or [])[:1]),
                    "trap_color": hit.get("trap_color"),
                    "user_is_victim": _user_is_victim,
                    "success_message": hit.get("success_message"),
                    "lesson": trap_lesson(played_san_so_far, hit),
                }
        else:
            step_index = active_trap_step_cursor
            if match_trap_line_step(active_trap, move_san, step_index):
                step_label = "victim_falls" if step_index % 2 == 0 else "trap_player_punishes"
                step_expl = ""
                steps = active_trap.get("trap_line_steps") or []
                if step_index < len(steps):
                    step_expl = steps[step_index].get("explanation", "")
                next_mv = None
                if step_index + 1 < len(active_trap["trap_line"]):
                    next_mv = active_trap["trap_line"][step_index + 1]
                _step_trap_color = (active_trap.get("trap_color") or "").lower()
                _step_user_is_victim = bool(
                    _step_trap_color
                    and (user_color or "").lower() != _step_trap_color
                )
                trap_record = {
                    "name": active_trap["name"],
                    "family": active_trap["family"],
                    "description": active_trap["description"],
                    "step": step_index + 1,
                    "step_label": step_label,
                    "step_explanation": step_expl,
                    "completed_by_user": active_trap_setup_completed_by_user,
                    "this_move_by_user": bool(is_user),
                    "next_expected_move": next_mv,
                    "trap_color": active_trap.get("trap_color"),
                    "user_is_victim": _step_user_is_victim,
                    "success_message": active_trap.get("success_message"),
                }
                if step_index == 0:
                    # The bait is taken. The card teaches what that runs
                    # into from the same facts the setup card proved, read
                    # on the position before the grab.
                    trap_record["bait_taken"] = True
                    trap_record["grab_ply"] = len(played_san_so_far)
                    trap_record["lesson"] = trap_lesson(
                        played_san_so_far[:-1], active_trap)
                    trap_record["trap"] = active_trap
                active_trap_step_cursor = step_index + 1
                if active_trap_step_cursor >= len(active_trap["trap_line"]):
                    active_trap = None
                    active_trap_step_cursor = 0
            else:
                # Player deviated from trap_line — drop tracking.
                active_trap = None
                active_trap_step_cursor = 0
    except Exception as _trap_exc:
        logger.info(f"[trap] detect failed on move {full_move_number}: {_trap_exc}")
        trap_record = None

    return (
        trap_record,
        active_trap,
        active_trap_setup_completed_by_user,
        active_trap_step_cursor,
    )


def select_shape_pattern_record(
    *,
    fen_before: str,
    board: chess.Board,
    move: chess.Move,
    move_san: str,
    prev_move: Optional[chess.Move],
    eval_data: Dict[str, Any],
    pv_after_played: Optional[List[str]],
    severity: str,
    full_move_number: Optional[int],
    shapes_fired_this_game: Set[str],
) -> Optional[Dict[str, Any]]:
    """A6: shape pattern selection (pre-move detect + post-move detect).

    Mohit "go for all" 2026-05-26 (auto-propagation arc). Extracted
    verbatim from game_decryption_v5_service.py lines 3798-3903.

    Two passes:
      1. PRE-MOVE: select_shape_for_position on chess.Board(fen_before).
         If matched, runs v80.3 mover-departs suppression — when the
         played move's FROM square equals the pattern's mover anchor
         (and TO != mover), the move BREAKS the pattern, so suppress
         the attribution rather than caption "Be7 — Pin" on a move
         that ACTUALLY MOVES the pinning bishop away.

      2. POST-MOVE (fallback): if pre-move returned None AND severity
         in {mistake, blunder, opp_mistake, opp_blunder} AND
         pv_after_played present, run detect_all_shapes on the
         post-move board (the one passed as `board`), filter to
         patterns with detect_phase=post_move, verify against engine
         (opp's pv_after_played[0] is the executing move), pick the
         highest-priority candidate.

    `shapes_fired_this_game` is mutated when post-move shape fires
    (the set tracks once-per-game so we don't repeat the same
    "you walked into this" geometry).

    Returns the shape_pattern_record dict (with pattern_id,
    pattern_name, pattern_desc, mover, targets, executing_move,
    evidence) or None.

    Imports are lazy (services.shape_layer / services.shape_patterns)
    so we don't pay cost on every move when no shape fires.
    """
    # Lazy import to mirror V5 service's optional-import pattern.
    try:
        from services.shape_layer import select_shape_for_position as _select_shape_for_position
    except Exception:
        _select_shape_for_position = None
    try:
        from services.shape_detectors import detect_all_shapes as _detect_all_shapes
    except Exception:
        _detect_all_shapes = None
    try:
        from services.shape_patterns import PATTERNS_BY_ID as _SHAPE_PATTERNS_BY_ID
    except Exception:
        _SHAPE_PATTERNS_BY_ID = None
    try:
        from services.shape_detectors import verify_with_engine_data as _verify_shapes_with_engine
    except Exception:
        _verify_shapes_with_engine = None

    shape_pattern_record: Optional[Dict[str, Any]] = None

    # ── Pre-move shape detection ────────────────────────────────
    if _select_shape_for_position is not None:
        try:
            pre_move_board = chess.Board(fen_before)
            shape_pattern_record = _select_shape_for_position(
                pre_move_board,
                eval_data={"best_move_uci": eval_data.get("best_move_uci", "")},
                shapes_fired_this_game=shapes_fired_this_game,
                prev_move=prev_move,
            )
        except Exception as _shape_exc:
            logger.info(f"[shape_v3] detect failed on move {full_move_number}: {_shape_exc}")
            shape_pattern_record = None

        # v80.3 mover-departs suppression.
        if shape_pattern_record:
            _mover_sq = shape_pattern_record.get("mover")
            if _mover_sq:
                try:
                    _from_name = chess.square_name(move.from_square)
                    _to_name = chess.square_name(move.to_square)
                    if _from_name == _mover_sq and _to_name != _mover_sq:
                        logger.info(
                            f"[shape_v3] suppressing {shape_pattern_record.get('pattern_id')} "
                            f"on m{full_move_number} {move_san} — move breaks the pattern "
                            f"(mover {_mover_sq} departs)"
                        )
                        shape_pattern_record = None
                except Exception:
                    pass

    # ── Post-move shape detection (fallback) ────────────────────
    # Fires when player walked into a tactical geometry: gate is
    # cp_loss-tier (severity ∈ {mistake, serious, blunder, opp_*}).
    # "serious" (250-399cp) was missing from the gate until 2026-05-26
    # — added as part of the v100 central-layer convergence after
    # surfacing during V5 refactor verification.
    if (
        shape_pattern_record is None
        and _detect_all_shapes is not None
        and _SHAPE_PATTERNS_BY_ID is not None
        and _verify_shapes_with_engine is not None
        and severity in (
            "mistake", "serious", "blunder",
            "opp_mistake", "opp_serious", "opp_blunder",
        )
        and pv_after_played
    ):
        try:
            post_move_board = board.copy()
            opp_best_uci = ""
            try:
                opp_best_uci = post_move_board.parse_san(pv_after_played[0]).uci()
            except Exception:
                opp_best_uci = ""
            post_phase_ids = {
                pid for pid, p in _SHAPE_PATTERNS_BY_ID.items()
                if p.get("detect_phase") == "post_move"
            }
            if post_phase_ids:
                all_post = _detect_all_shapes(post_move_board, prev_move=move)
                post_candidates = [c for c in all_post if c["pattern_id"] in post_phase_ids]
                post_candidates = _verify_shapes_with_engine(
                    post_candidates, {"best_move_uci": opp_best_uci}
                )
                if post_candidates:
                    post_candidates.sort(
                        key=lambda c: -_SHAPE_PATTERNS_BY_ID[c["pattern_id"]].get("priority", 0)
                    )
                    ev = post_candidates[0]
                    spec = _SHAPE_PATTERNS_BY_ID[ev["pattern_id"]]
                    shape_pattern_record = {
                        "pattern_id":     ev["pattern_id"],
                        "pattern_name":   spec.get("name", ""),
                        "pattern_desc":   spec.get("description", ""),
                        "mover":          ev.get("mover"),
                        "targets":        ev.get("targets", []),
                        "executing_move": ev.get("executing_move"),
                        "evidence":       ev.get("evidence", ""),
                    }
                    shapes_fired_this_game.add(ev["pattern_id"])
        except Exception as _post_shape_exc:
            logger.info(
                f"[shape_post_move] detect failed on move {full_move_number}: "
                f"{_post_shape_exc}"
            )

    if shape_pattern_record:
        try:
            from services.detector_quality import (
                QualitySurface as _QualitySurface,
                can_influence as _can_detector_influence,
                shape_quality_id as _shape_quality_id,
            )
            if not _can_detector_influence(
                _shape_quality_id(shape_pattern_record.get("pattern_id", "")),
                _QualitySurface.CAPTION,
            ):
                shape_pattern_record = None
        except Exception:
            shape_pattern_record = None

    return shape_pattern_record


def inject_board_state_describer_clause(
    caption_facts: Dict[str, Any],
    *,
    fen_before: str,
    move_san: str,
    user_color: str,
    full_move_number: Optional[int],
    bs_recent_window: List[Set[str]],
    bs_window_size: int = 1,
) -> None:
    """A7: board_state_describer pass with v78 anti-repeat window.

    Mohit "go for all" 2026-05-26 (auto-propagation arc). Extracted
    verbatim from game_decryption_v5_service.py lines 3602-3643.
    Default bs_window_size=1 mirrors _BS_WINDOW_SIZE in V5 service
    (suppress only immediately-consecutive repeats).

    Runs UNCONDITIONALLY — each bs_* metric self-gates via its own
    threshold so clean positions return 0 facts naturally. Selects
    top 3 facts (max 2 per category), filters out fact_ids that
    fired in the last `bs_window_size` moves to avoid same-observation
    spam across consecutive moves, renders R12_blunder templates,
    joins into caption_facts["board_state_clause"].

    bs_recent_window is a list-of-sets the caller maintains across
    moves. This function appends a new set of fact_ids to it and
    trims to bs_window_size.

    MUTATES caption_facts AND bs_recent_window in place.
    """
    try:
        from services.board_state_describer import describe_board_state, select_top_facts
        from services.caption_templates import render_template
        _b = chess.Board(fen_before)
        _b.push_san(move_san)
        _fen_after = _b.fen()
        # Parth Class B (fb_04395de2ad67): suppress all bs_* state clauses
        # on OPPONENT moves. The bs_* facts describe the USER's permanent
        # board state — they are useful as fallback context on USER moves
        # when no concrete why-clause fires, but on opp moves (e.g. opp_
        # inaccuracy where the bishop just slid away to escape attack)
        # they pile on as a 3-fact stat dump ("Opponent has developed N
        # pieces; you've developed 0. Your rook has only 0 legal moves.
        # Opp attacks center 6 times…"), which adds noise without teaching
        # anything about the move that just happened. Opp moves get their
        # own narration via R12 opp variants — keep those clean.
        try:
            _uc_norm = (user_color or "").lower()
            _user_is_white = _uc_norm == "white"
            _mover_color = chess.Board(fen_before).turn
            _mover_is_user = (_mover_color == chess.WHITE) == _user_is_white
        except Exception:
            _mover_is_user = True
        if not _mover_is_user:
            return
        _bs_facts = describe_board_state(
            fen_after=_fen_after,
            user_color=(user_color or ""),
            move_number=full_move_number or 0,
        )
        # Mohit Day 3 Issue A (2026-05-30): cut to TOP-1 fact only. The
        # board_state_clause appears either (a) as a why-clause tail after
        # "X is a mistake. Y was better." or (b) as the standalone
        # caption when nothing else fires. In case (a), multiple bs
        # facts read as a stat dump ("Your bishop on h6 is alone in
        # opponent territory. Opponent attacks the center 4 times; you
        # attack it 1 time.") that doesn't explain the actual mistake.
        # In case (b), one strong fact is more readable than three weak
        # ones concatenated. Was n=3, max_per_category=2.
        _top = select_top_facts(_bs_facts, n=1, max_per_category=1)
        # Parth fb_57d99cb6de27 / fb_fc5fe6cd1c30: suppress
        # bs_king_shield_broken when the user's move was a CAPTURE.
        # "Your king has lost N shelter pawns" is a permanent state
        # fact; on an offensive user-capture (Nxh3+, Qxd6, ...) the
        # mention is irrelevant noise — the move story is about the
        # capture, not the user's own king. We keep the fact on
        # defensive / quiet user moves and on all opponent moves
        # (where shelter context amplifies the threat narrative).
        try:
            _b_before = chess.Board(fen_before)
            _move_obj = _b_before.parse_san(move_san)
            _played_was_capture = _b_before.is_capture(_move_obj)
            _mover_color = _b_before.turn
            _uc_norm = (user_color or "").lower()
            _user_is_white = _uc_norm == "white"
            _mover_is_user = (_mover_color == chess.WHITE) == _user_is_white
        except Exception:
            _played_was_capture = False
            _mover_is_user = True
        if _played_was_capture and _mover_is_user:
            _top = [_bf for _bf in _top if _bf.fact_id != "bs_king_shield_broken"]
        # v78 — filter out fact_ids already fired in the last N moves.
        if _top and bs_recent_window:
            _recent_ids: set = set()
            for _w in bs_recent_window:
                _recent_ids.update(_w)
            _top = [_bf for _bf in _top if _bf.fact_id not in _recent_ids]
        bs_recent_window.append({_bf.fact_id for _bf in _top})
        if len(bs_recent_window) > bs_window_size:
            bs_recent_window.pop(0)
        if _top:
            _rendered: list = []
            for _bf in _top:
                _merged = {**caption_facts, **_bf.placeholders}
                _txt = render_template("R12_blunder", _bf.fact_id, _merged)
                if _txt:
                    _rendered.append(_txt)
            if _rendered:
                caption_facts["board_state_clause"] = " ".join(_rendered)
    except Exception:
        pass


def _extract_caption_severity_word(caption_text: str) -> Optional[str]:
    """Pull the severity WORD out of a rendered R12 caption.

    Mohit 2026-05-31 (Lab board-badge alignment): R12 picks a tier via
    severity_tiers rules (with bumps for played_smaller_win, canonical-
    mistake-stayed-balanced, etc.) and renders one of the fixed
    severity_phrases. The TIER itself isn't exposed as a structured
    field anywhere — only the rendered text contains the verdict word.

    Downstream surfaces (Lab badge, mastery cards) need that word to
    keep their visual classification in sync with the caption text.
    Easiest: parse the fixed phrases here, expose the result on
    TeachingMeta.caption_severity_word.

    Returns one of {"blunder", "mistake", "inaccuracy"} when R12
    produced a severity caption, or None for clean / R15 / opening /
    silent captions. "serious mistake" maps to "mistake" because the
    consumers (badge palette, mastery filters) don't have a separate
    "serious" bucket.

    The phrases match R12_blunder.json severity_phrases:
      blunder    -> "is a major blunder"
      serious    -> "is a serious mistake"
      mistake    -> "is a mistake"
      inaccuracy -> "is an inaccuracy"
    """
    if not caption_text:
        return None
    t = caption_text.lower()
    # BOTH wordings, because this parses text that is already STORED.
    #
    # Mohit on the rendered caption: "very very very difficult english, it
    # needs to be simplest like a 10 year old can understand". "is an
    # inaccuracy" is not a phrase a ten-year-old owns, so the authored
    # severity_phrases became "was a big / bad / small mistake". Captions
    # written before that change still say "is a major blunder", and the
    # Lab badge and mastery cards derive their colour from this function --
    # dropping the old phrases would blank the badge on every card already
    # in the database.
    #
    # Order matters: the qualified phrases are checked before the bare
    # "a mistake" so "big"/"bad"/"small" are not swallowed by it.
    for phrase, word in (
        ("is a major blunder", "blunder"),
        ("was a big mistake", "blunder"),
        ("is a serious mistake", "mistake"),
        ("was a bad mistake", "mistake"),
        ("is an inaccuracy", "inaccuracy"),
        ("was a small mistake", "inaccuracy"),
        ("is a mistake", "mistake"),
        ("was a mistake", "mistake"),
    ):
        if phrase in t:
            return word
    return None


def best_move_is_no_mistake(caption: Optional[str], played_san: str) -> Optional[str]:
    """"Kc8 was a small mistake." about the best move there says what it was, and
    stops: what follows was written to explain a mistake."""
    import re
    if re.match(rf"{re.escape(played_san)} was an? (?:\w+ )?mistake\.", caption or ""):
        return f"{played_san} was the best move here."
    return caption


def classify_caption_tier(
    *,
    caption_text: str,
    rule_name: str,
) -> str:
    """A8: caption_classifier tier classification.

    Mohit "go for all" 2026-05-26 (auto-propagation arc). Extracted
    verbatim from game_decryption_v5_service.py lines 4067-4075.

    Returns "HIGH" / "MID" / "LOW" / "NONE". HIGH means the caption
    has real teaching content; the move record sets
    has_teaching_content=True only when tier=="HIGH".

    Lazy-imports caption_classifier so consumers without it
    (or PWC live calls where the classifier hasn't loaded yet)
    degrade to "NONE" cleanly.
    """
    try:
        from services.caption_classifier import classifier as _caption_classifier
        return _caption_classifier.classify(
            caption_text or "",
            rule_name or "",
        ).get("tier") or "NONE"
    except Exception:
        return "NONE"


_PHASE2_ATTACKS_RE = __import__("re").compile(
    r"\battacks?\s+(?:the\s+)?(?:undefended\s+)?"
    r"(king|queen|rook|bishop|knight|pawn)"
    r"\s+on\s+([a-h][1-8])\b",
    flags=__import__("re").IGNORECASE,
)


def _verify_phase2_attack_claims(
    *,
    caption_text: str,
    fen_before: str,
    best_move_san: Optional[str],
    pv_after_best: List[str],
) -> Optional[Tuple[str, str]]:
    """Phase 2 semantic check: when the caption claims that best_move
    attacks the {piece} on {square}, verify the claim survives the
    natural opp reply (PV[1] of pv_after_best). Returns (claim_text,
    fail_reason) on the first failed claim, or None when all claims
    pass / no claims found.

    No engine spawn — uses pv_after_best already on MoveInputs (computed
    at analysis time at higher depth). When PV is empty / best_move is
    None, returns None (cannot verify -> trust the detector).

    Catches the Bxc6/b7 class at the CAPTION layer as a backstop: if a
    detector misses the survival check (today: active_defense /
    same_piece_better_square / pawn_kicks_piece all have it; future
    detectors may not), this still catches the illusory claim.
    """
    if not caption_text or not best_move_san or not pv_after_best:
        return None
    if len(pv_after_best) < 2:
        return None  # need opp's reply to verify

    matches = list(_PHASE2_ATTACKS_RE.finditer(caption_text))
    if not matches:
        return None

    try:
        board = chess.Board(fen_before)
        bm = board.parse_san(best_move_san)
        board.push(bm)
        opp_reply = board.parse_san(pv_after_best[1])
        board.push(opp_reply)
    except Exception:
        return None  # PV parse failure — trust the detector

    bm_to_sq = bm.to_square

    for m in matches:
        piece_name = m.group(1).lower()
        sq_name = m.group(2).lower()
        try:
            claimed_sq = chess.parse_square(sq_name)
        except Exception:
            continue

        # 1. Is the mover (best_move's piece) still on the board after
        #    opp's PV[1] reply? If not, "X attacks Y" is illusory.
        piece_at_dest = board.piece_at(bm_to_sq)
        if piece_at_dest is None:
            return (
                m.group(0),
                f"best_move's piece doesn't survive opp's {pv_after_best[1]} "
                f"(captured) — 'attacks the {piece_name} on {sq_name}' is illusory",
            )

        # 2. Does the mover still ATTACK the claimed square?
        attacks_now = board.attacks(bm_to_sq)
        if claimed_sq not in attacks_now:
            return (
                m.group(0),
                f"best_move's piece on {chess.square_name(bm_to_sq)} no longer "
                f"attacks {sq_name} after opp's {pv_after_best[1]}",
            )

        # 3. Is the target piece still on the claimed square?
        target_piece = board.piece_at(claimed_sq)
        if target_piece is None:
            return (
                m.group(0),
                f"no piece on {sq_name} after opp's {pv_after_best[1]} — "
                f"'attacks the {piece_name} on {sq_name}' is illusory",
            )

    return None


def weak_pawn_count_sentence(contested: Optional[Dict[str, Any]]) -> str:
    """The sentence for a contested weak PAWN, or "" when there is none.

    Pawn-only is a correctness filter, not a preference: every other
    piece answers an extra attacker by moving, so "attack it more often
    than they defend it" would be false. Measured over 36,380 flagged
    cards, 2,698 non-pawn targets (knight 851, bishop 760, rook 564,
    queen 523) would have been taught a rule that does not hold.

    Short on purpose. The word cap cuts at the LAST sentence boundary,
    so a long append is the first thing silently deleted -- the original
    26-word wording put Mohit's own card at 56 of 60.
    """
    ct = contested or {}
    if ct.get("piece") != "pawn":
        return ""
    if int(ct.get("defenders") or 0) < 1:
        return ""
    square = ct.get("square") or ""
    if not square:
        return ""
    if ct.get("verdict") == "wins":
        return (f"You attack {square} more often than they defend it. "
                f"That is how a weak pawn falls.")
    if ct.get("verdict") == "level":
        return (f"You attack {square} as often as they defend it. "
                f"One more attacker wins it.")
    return ""


# A material claim stands only on a mistake or worse: on an inaccuracy a pawn
# claim contradicts the eval the card carries (the ledger's own rule, ho20 and
# ho18 in the why-engine regression set). The card's rating-aware severity is
# the one that decides.
MATERIAL_CLAIM_SEVERITIES = ("mistake", "serious", "blunder")


_LESSON_START_RE = _re_pb.compile(
    r"^(?:When|Whenever|Before|Always|Never|Late in|Early|In the endgame|"
    r"Look for|Check|Count|Keep|Ask)\b")


def _ends_with_lesson(caption: str) -> bool:
    """True when the caption's last sentence is a transferable instruction
    ("When X, do Y.", "Before every move, ask ..."), the card's lesson ending."""
    sentences = [x.strip() for x in _re_pb.split(r"(?<=[.!?])\s+", (caption or "").strip()) if x.strip()]
    return bool(sentences) and bool(_LESSON_START_RE.match(sentences[-1]))


def reply_gap_sentence(gap: Optional[Dict[str, Any]],
                       mover_is_user: bool = True,
                       severity: Optional[str] = None,
                       subject: Optional[str] = None) -> str:
    """The sentence(s) for facts["reply_gap"], or "" when there is none.

    CHECK is one ply deep, derived from the board and both stored lines.
    Measured over 8,880 flagged cards: when a check separates the two
    replies it favours the engine's move 80.1% of the time. attacks_us
    (64.5%) and takes_centre (59.4%) were measured and deliberately NOT
    used -- too close to a coin flip to be worth a sentence.

    MATERIAL is the exchange ledger's sentence (services.reasoning.
    differential.exchange_sentence / material_claim), already worded for
    the mover, so the card and the Why button say the same thing about
    the same exchange. It replaced the one-ply capture sentence on
    2026-11-06: "That lets them take the rook on e7 with Qxe7" named the
    first capture of an exchange the mover came out of two pawns up.
    `severity` is the card's practical tier; without a mistake-or-worse
    tier the material sentence is withheld.

    The percentage is not a truth rate: whether their reply gives check
    is checked on that board and is simply true. It is how often the
    fact is the DISCRIMINATING one, so a miss is secondary, not false.
    """
    gap = gap or {}
    reply = (gap.get("their_reply") or "").strip()
    allows = gap.get("allows") or []
    if not reply or not allows:
        return ""
    # Whose reply this is depends on who moved. The sentence was written for
    # a USER card -- "you played X, that lets THEM answer" -- and hardcoded
    # "them". On an opponent card the mover is the opponent, so the same
    # words hand their mistake's punishment to them: Mohit 2026-10-17 read
    # "Opponent's Bd6 is a serious mistake ... That lets them play Qh5 with
    # check", where Qh5+ is HIS move and the whole point of the card.
    who = "them" if mover_is_user else "you"
    # `subject` names the played move when "That" would point at the wrong
    # one. Appended after "Rxe7 was better here.", "That lets them play
    # Qxe1 with check" read as the better move's consequence, which is
    # false: after Rxe7 their queen is gone (2026-11-12, 7286e2f5 m25/m26).
    lead = f"{subject} lets" if subject else "That lets"
    parts = []
    if "check" in allows:
        parts.append(f"{lead} {who} play {reply} with check.")
    material = gap.get("material") or {}
    if ("material" in allows and (material.get("text") or "").strip()
            and severity in MATERIAL_CLAIM_SEVERITIES):
        parts.append(material["text"].strip())
    return " ".join(parts)


# A capture claim about the RECOMMENDED move belongs to the board that move is
# made FROM. The Phase 1 audit in _verify_and_recover_caption runs against
# fen_after -- "what the player sees" -- which is right for "your queen on a7"
# and wrong the moment the played move captured on the same square the better
# move would have, because the player's own piece is standing on the target by
# then:
#
#     "Ndxf2 was a small mistake. Ngxf2 was better -- it takes the pawn on f2."
#     rejected: square f2 has a knight, not a pawn
#
# Measured over 60 games on the stored rows exactly as they ship: 23
# rejections, 4 of them this shape, and every one of the four is a free-capture
# lesson being replaced by a bare severity line.
#
# The pair is proved at the best move's OWN ply, off fen_before. Three
# candidate rules recovered the same 4 captions on that sample -- "true on
# fen_before", "true on fen_before and the caption names the best move", and
# this one -- so the narrowest wins, because it is the only one that binds the
# claim to a ply instead of asking whether the piece sat there at some point.
# The loose version cleared "bxc6+ ... takes the pawn on c6", which is false:
# bxc6+ is en passant and takes the pawn on c5, and ('pawn', 'c6') had reached
# the allow-set from a later Nxc6 in the stored line. A claim is checked
# against the ply it belongs to (e0372d20).
#
# A claim about a capture further down the line is deliberately NOT covered
# here. That needs the line walked to the winning ply, and its own evidence.
_CAPTURE_VERB_RE = _re_pb.compile(
    r"\b(?:takes?|captures?|wins?|won|removes?)\s+(?:the\s+)?$", _re_pb.I)
_CLAIM_PIECE_RE = _re_pb.compile(
    r"\b(knight|bishop|rook|queen|king|pawn)\b", _re_pb.I)
_CLAIM_SQUARE_RE = _re_pb.compile(r"\b([a-h][1-8])\b", _re_pb.I)


def _claim_piece_square(claim_text: str) -> Optional[Tuple[str, str]]:
    """The (piece, square) that a claim like 'the pawn on f2' names."""
    piece = _CLAIM_PIECE_RE.search(claim_text or "")
    square = _CLAIM_SQUARE_RE.search(claim_text or "")
    if not piece or not square:
        return None
    return piece.group(1).lower(), square.group(1).lower()


def _best_move_capture_pair(
    fen_before: str,
    best_move_san: Optional[str],
) -> Optional[Tuple[str, str]]:
    """What the better move itself captures, read off fen_before.

    One definition, in narrator_claim_verifier, because the same proof now
    clears the same claim at three gates: this one, the VERIFY_SOFTENED gate
    in game_decryption_v5_service, and the strict FINAL_VERIFY_SOFTENED gate
    below. A second copy here would be the next thing to drift
    (feedback_single_source_of_truth).
    """
    from services.narrator_claim_verifier import best_move_capture_pair
    return best_move_capture_pair(fen_before, best_move_san)


def _clear_best_move_capture_claims(
    audit,
    caption: str,
    *,
    fen_before: str,
    best_move_san: Optional[str],
    pv_after_best: Optional[Sequence[str]] = None,
    played_san: Optional[str] = None,
    pv_after_played: Optional[Sequence[str]] = None,
    user_color: Optional[str] = None,
) -> int:
    """Pass the piece-on-square claims a stored line proves at its own ply.

    Mutates the audit in place and returns how many were cleared. Only a
    capture PHRASE is eligible -- "it takes the pawn on f2" -- so a
    current-location claim like "your knight on f2" is still judged on the
    board the player is looking at.

    Two proofs, both from narrator_claim_verifier so the three gates share
    one definition:

      * the better move's OWN capture, for "exd4 was better -- it takes
        the knight on d4", where the played Qxd4 is sitting on the target
        by the time the audit sees the board;
      * a capture named further down the line, for Mohit's fork trick --
        "dxe4 wins the knight on e4" -- where Nxe4 takes a PAWN and the
        knight is the one the recapture puts there.

    Both are bound to a ply, and the second to the move the sentence
    names, which is what keeps the en-passant "pawn on c6" refused.
    """
    from services.narrator_claim_verifier import (
        _claim_names_a_proved_capture, named_capture_owner_matches)

    proved = _best_move_capture_pair(fen_before, best_move_san)
    facts = {
        "fen_before": fen_before,
        "best_move_san": best_move_san,
        "pv_after_best": list(pv_after_best or ()),
        "move_san": played_san,
        "pv_after_played": list(pv_after_played or ()),
        "user_color": user_color,
    }
    cleared = 0
    lowered = (caption or "").lower()
    for claim in getattr(audit, "claims", None) or []:
        if getattr(claim, "verdict", None) != "fail":
            continue
        if getattr(claim, "kind", None) != "piece_on_square":
            continue
        text = getattr(claim, "text", "") or ""
        at = lowered.find(text.lower())
        if at < 0:
            continue
        if not _CAPTURE_VERB_RE.search(caption[max(0, at - 24):at]):
            continue
        pair = _claim_piece_square(text)
        if pair is None:
            continue
        if pair == proved:
            why = (f"the better move {best_move_san} captures the "
                   f"{pair[0]} on {pair[1]}")
        elif _claim_names_a_proved_capture(
                caption, at, pair[0], pair[1], facts):
            # "their queen" / "your queen" is a claim too. The audit failed
            # some of these on colour alone ("piece on d6 is white, but text
            # says 'their'"), and the same SAN can capture twice in a line,
            # so the capture that clears the claim must be of that side's
            # piece. A claim with no owner word is cleared as before.
            _owner = _re_pb.match(r"\s*(your|their)\b", text, _re_pb.I)
            if _owner and user_color and not named_capture_owner_matches(
                    caption, at, pair[0], pair[1],
                    _owner.group(1).lower() == "your", facts):
                continue
            why = (f"the line captures the {pair[0]} on {pair[1]} at the "
                   f"ply the sentence names")
        else:
            continue
        claim.verdict = "pass"
        claim.detail = f"{claim.detail}; cleared: {why}"
        cleared += 1
    return cleared


def _clear_best_move_relation_claims(
    audit,
    caption: str,
    *,
    fen_before: str,
    best_move_san: Optional[str],
    pv_after_best: Optional[Sequence[str]] = None,
) -> int:
    """Pass the piece-on-square claims the better move's own relation proves.

    The sibling of _clear_best_move_capture_claims for the other verb family.
    Mohit 2026-11-06, Rxe7 of 3628ebef move 32: R12 wrote "Re6+ was better --
    it also hits the knight on e7", true on the board Re6+ is played on, and
    the Phase 1 audit judged it on the board after Rxe7, where the player's own
    rook now stands on e7. The whole sentence went and the bare severity line
    took its place. The proof is narrator_claim_verifier.best_move_relation_proves,
    so the three gates share one definition (feedback_single_source_of_truth).
    The stored line after the better move goes with it: the proof also asks
    that the relation survive the opponent's first reply.
    """
    from services.narrator_claim_verifier import best_move_relation_proves

    facts = {"fen_before": fen_before, "best_move_san": best_move_san,
             "pv_after_best": list(pv_after_best or [])}
    cleared = 0
    lowered = (caption or "").lower()
    for claim in getattr(audit, "claims", None) or []:
        if getattr(claim, "verdict", None) != "fail":
            continue
        if getattr(claim, "kind", None) != "piece_on_square":
            continue
        text = getattr(claim, "text", "") or ""
        at = lowered.find(text.lower())
        if at < 0:
            continue
        pair = _claim_piece_square(text)
        if pair is None:
            continue
        if not best_move_relation_proves(caption, at, pair[0], pair[1], facts):
            continue
        claim.verdict = "pass"
        claim.detail = (f"{claim.detail}; cleared: the better move {best_move_san} "
                        f"makes that relation to the {pair[0]} on {pair[1]} on the "
                        f"board it is played on")
        cleared += 1
    return cleared


def _verify_and_recover_caption(
    *,
    caption_payload: Dict[str, Any],
    fen_before: str,
    played_move: chess.Move,
    user_color: str,
    played_san: str,
    best_move_san: Optional[str],
    pv_after_best: List[str],
    severity_practical: str,
    mover_is_user: bool,
    pv_after_played: Optional[List[str]] = None,
) -> Optional[Dict[str, Any]]:
    """Post-render board-grounding check.

    Mohit 2026-05-30 "wire it in": every rendered caption gets a Phase 1
    audit against the post-played-move FEN. If a piece-on-square claim
    is hallucinated (or wrong piece type / wrong color), the variant is
    REPLACED — not silenced — by a bare severity caption that makes
    only the irreducibly-true claims (the SAN that was played, the
    severity tier, optionally the best move SAN).

    Recovery chain when verify fails:
      1. Bare R12-style severity caption — never references squares or
         piece counts, so it cannot hallucinate.
      2. If no severity / no best move (clean move): "{played_san}." —
         factual mention only.

    Returns a telemetry dict for every path. verdict is pass,
    fail_recovered, not_applicable, or not_run. This lets persistent
    concept events distinguish verified evidence from silence.

    The verifier itself is the one from scripts/content_correctness_audit.
    Mutates caption_payload in place; raising is OK (the caller has a
    try/except that preserves the original on crash).
    """
    text_in = (caption_payload.get("caption") or "").strip()
    if not text_in:
        return {"verdict": "not_applicable", "reason": "empty_caption"}

    # Build the post-played-move board (Phase 1 claims like "your queen
    # on a7" reference the position AFTER the played move, which is what
    # the player sees in the UI).
    try:
        post_board = chess.Board(fen_before)
        post_board.push(played_move)
        fen_after = post_board.fen()
    except Exception:
        return {"verdict": "not_run", "reason": "invalid_position_or_move"}

    try:
        from scripts.content_correctness_audit import audit_text_against_fen
    except Exception:
        return {"verdict": "not_run", "reason": "verifier_unavailable"}

    try:
        audit = audit_text_against_fen(
            text=text_in,
            fen=fen_after,
            user_color=user_color or "white",
            engine=None,  # Phase 1 (piece-on-square) only
        )
    except Exception:
        return {"verdict": "not_run", "reason": "verifier_error"}

    # A claim about the better move is judged on the board that move is made
    # from, not on the one the played move created. See
    # _clear_best_move_capture_claims.
    try:
        # The played line goes with it. The clear was written to prove a
        # capture named further down EITHER stored line, and for the played
        # line it never could: this function was not given that line, so
        # "lets you play e6, and Rxc4 then takes their queen on c4" was
        # judged on the board after the played move, where c4 is empty, and
        # the whole caption was replaced. Traced over 60 games 2026-11-06:
        # 58 of 99 replaced captions were this sentence, and all 58 replay
        # true at the ply the taking move is played.
        _cleared = _clear_best_move_capture_claims(
            audit, text_in,
            fen_before=fen_before, best_move_san=best_move_san,
            pv_after_best=pv_after_best or [], played_san=played_san,
            pv_after_played=pv_after_played or [], user_color=user_color)
    except Exception:
        _cleared = 0
    if _cleared:
        logger.info(
            "[caption_verifier] cleared %d capture claim(s) proved by the "
            "better move %s", _cleared, best_move_san)
    try:
        _cleared_relation = _clear_best_move_relation_claims(
            audit, text_in, fen_before=fen_before, best_move_san=best_move_san,
            pv_after_best=pv_after_best)
    except Exception:
        _cleared_relation = 0
    if _cleared_relation:
        logger.info(
            "[caption_verifier] cleared %d relation claim(s) made by the "
            "better move %s", _cleared_relation, best_move_san)

    phase1_failed = (audit.overall == "fail")

    # Phase 2 (semantic): check "best_move attacks X on Y" survives opp PV[1].
    # No engine spawn — uses cached pv_after_best from MoveInputs (computed
    # at analysis-time depth in analysis_worker, OR by PWC's coach_opponent
    # which was about to run engine anyway). Render cost stays at ~50ms.
    phase2_fail: Optional[Tuple[str, str]] = None
    if not phase1_failed:
        # Only check Phase 2 when Phase 1 passed — if Phase 1 already failed
        # we'll recover anyway; no point doing more work.
        try:
            phase2_fail = _verify_phase2_attack_claims(
                caption_text=text_in,
                fen_before=fen_before,
                best_move_san=best_move_san,
                pv_after_best=pv_after_best or [],
            )
        except Exception:
            phase2_fail = None  # verifier crash — leave caption alone

    if not phase1_failed and phase2_fail is None:
        return {
            "verdict": "pass",
            "phase1": "pass",
            "phase2": "pass",
        }

    # Build the recovery caption — bare severity, no piece claims.
    _severity_phrases = {
        "blunder": "is a major blunder",
        "serious": "is a serious mistake",
        "mistake": "is a mistake",
        "inaccuracy": "is an inaccuracy",
    }
    sev_phrase = _severity_phrases.get((severity_practical or "").lower(), "")
    if mover_is_user and sev_phrase and best_move_san and best_move_san != played_san:
        recovery = f"{played_san} {sev_phrase}. {best_move_san} was better."
    elif mover_is_user and sev_phrase:
        recovery = f"{played_san} {sev_phrase}."
    elif (not mover_is_user) and sev_phrase:
        # "Your opponent played e6. That was a small mistake." -- two short
        # sentences instead of a possessive noun phrase.
        #
        # Mohit on "Opponent's e6 is an inaccuracy": "very very very
        # difficult english, it needs to be simplest like a 10 year old can
        # understand". A ten-year-old does not say "Opponent's e6", and the
        # severity phrases now read "was a big / bad / small mistake", which
        # needs a subject to attach to.
        recovery = f"Your opponent played {played_san}. That {sev_phrase}."
    elif best_move_san and best_move_san != played_san:
        # No phrase, but there IS a stronger move. `severity_practical` reads
        # "good" on plenty of cards the canonical tier calls a mistake (the two
        # tiers come from different classifiers), and every one of those used to
        # land on the bare "Nxh3." below -- a caption that says nothing at all,
        # which is the silence the coverage rule exists to prevent. Measured
        # 2026-09-30: 171 cards corpus-wide rendered as a lone SAN.
        #
        # Naming the stronger move asserts no verdict, and this function's own
        # contract already lists the best-move SAN among the irreducibly-true
        # claims recovery may make. It is strictly more than the SAN alone.
        # "stronger" and the possessive both go, for the same reason as the
        # severity branch above: a ten-year-old says "better", and says
        # "your opponent played e6", not "Opponent's e6".
        recovery = (f"{played_san}. {best_move_san} was better here."
                    if mover_is_user
                    else f"Your opponent played {played_san}. "
                         f"{best_move_san} was better.")
    else:
        # Clean move OR no severity and no alternative — acknowledge the SAN.
        recovery = f"{played_san}."

    prev_rule = caption_payload.get("rule_name") or "R_FALLBACK"
    failed_claims = [
        f"[{c.kind}] {c.text!r}: {c.detail}"
        for c in audit.claims if c.verdict == "fail"
    ]
    if phase2_fail is not None:
        failed_claims.append(f"[phase2_attack] {phase2_fail[0]!r}: {phase2_fail[1]}")
    logger.info(
        f"[caption_verifier] FAIL on '{text_in[:80]}' "
        f"(rule={prev_rule}): {'; '.join(failed_claims[:3])} "
        f"-> '{recovery}'"
    )
    caption_payload["caption"] = recovery
    caption_payload["rule_name"] = f"{prev_rule}→R_VERIFIER_RECOVERY"
    return {
        "original_text": text_in,
        "verdict": "fail_recovered",
        "recovery_text": recovery,
        "failed_claims": failed_claims,
    }


def apply_promotion_ladder_dispatch(
    *,
    caption_payload: Dict[str, Any],
    caption_facts: Dict[str, Any],
    trap_record: Optional[Dict[str, Any]],
    opening_record: Optional[Dict[str, Any]],
    shape_pattern_record: Optional[Dict[str, Any]],
    move_san: str,
    is_user: bool,
    cp_loss: int,
    best_move: Optional[str],
    principle_cue: str,
    principle_id_used: Optional[str],
    full_move_number: Optional[int],
) -> None:
    """A9: promotion ladder dispatch — builds promotion_facts from
    caption_facts + detector records, calls dispatch_promotion(), and
    if a promoted variant fires, overwrites caption_payload's caption
    + rule_name (rule_name becomes "{prev_rule}→{promoted_source}").

    Mohit "go for all" 2026-05-26 (auto-propagation arc). Extracted
    verbatim from game_decryption_v5_service.py lines 3854-3963.

    The promotion ladder logic lives entirely in JSON
    (promotion_ladder.json + R_PROMOTED_*.json). Python only builds
    the facts dict; the dispatcher handles priority order, when-
    conditions, variant selection, severity thresholds, source labels.

    MUTATES caption_payload in place.
    """
    try:
        from services.caption_templates import dispatch_promotion as _dispatch_promotion
    except Exception:
        return
    if _dispatch_promotion is None:
        return

    try:
        tn = (trap_record or {}).get("name") or ""
        on = (opening_record or {}).get("name") or ""
        sp_id = (shape_pattern_record or {}).get("pattern_id") or ""
        promotion_facts = {
            # Move-level facts
            "move_san": move_san,
            "is_user": is_user,
            "cp_loss": cp_loss or 0,
            "best_move": best_move,
            "best_move_differs": bool(best_move and best_move != move_san),
            # A generic Tier-2/3 never-silence FLOOR (R_TIER*) is a placeholder,
            # not a "real" caption — let the specific promotion fills (shape /
            # principle) override it. Otherwise the baked-in tier floor shadows
            # endgame-aware principles, e.g. a king move getting the WRONG "tidy
            # up the king, keeping it safe" instead of END_KING_ACTIVE's "Activate
            # the king." basic_mistake is cp-gated (>=50) so it can't fire on a
            # good move. 2026-06-23.
            "caption_empty": (
                not bool(caption_payload.get("caption"))
                or str(caption_payload.get("rule_name") or "").startswith("R_TIER")
            ),

            # Detector records (predicates use dotted access:
            # trap_record.step_label, opening_record.name, etc.)
            "trap_record": trap_record or {},
            "opening_record": opening_record or {},

            # Promotion-template facts
            "trap_name": tn,
            "trap_description": (trap_record or {}).get("description") or "",
            "this_move_by_user": bool((trap_record or {}).get("this_move_by_user")),
            "trap_name_slug": tn.lower().replace(" ", "_") if tn else "",
            "trap_user_is_victim": bool((trap_record or {}).get("user_is_victim")),
            "trap_next_expected_move": (
                "" if (trap_record or {}).get("next_move_is_the_defense")
                else (trap_record or {}).get("next_expected_move") or ""),
            "trap_color": (trap_record or {}).get("trap_color") or "",
            # Mohit 2026-05-28: per-step trap teaching. The trap_line_steps
            # in traps.json carry an `explanation` per move; this surfaces
            # the explanation for the current step so the punisher steps
            # (axb5, Qf3, etc.) celebrate the trap completion instead of
            # falling back to a generic 'takes the pawn' / 'threatens the
            # rook' caption. Game 65650b2b m6 Qf3: trap state active but
            # the winning move taught nothing.
            "trap_step_label": (trap_record or {}).get("step_label") or "",
            # What the trap is, proved on the board (trap_recognition.trap_lesson).
            **{f"trap_{k}": v for k, v in ((trap_record or {}).get("lesson") or {}).items()},
            "trap_step_explanation": (trap_record or {}).get("step_explanation") or "",
            "trap_outcome_kind": ((trap_record or {}).get("outcome") or {}).get("kind") or "",
            "trap_outcome_move": ((trap_record or {}).get("outcome") or {}).get("move") or "",

            "opening_name": on,
            "opening_summary": (opening_record or {}).get("summary") or "",
            "opening_name_slug": on.lower().replace(" ", "_") if on else "",

            "opening_intro_name": caption_facts.get("opening_intro_name"),
            "opening_intro_idea": caption_facts.get("opening_intro_idea"),

            "opening_theory_name": caption_facts.get("opening_theory_name"),
            "opening_theory_variation": caption_facts.get("opening_theory_variation"),
            "opening_theory_key_decision": caption_facts.get("opening_theory_key_decision"),
            "opening_theory_match_quality": caption_facts.get("opening_theory_match_quality"),
            "opening_theory_played_idea": caption_facts.get("opening_theory_played_idea"),
            "opening_theory_played_why_good": caption_facts.get("opening_theory_played_why_good"),
            "opening_theory_played_why_bad": caption_facts.get("opening_theory_played_why_bad"),
            "opening_theory_played_consequence": caption_facts.get("opening_theory_played_consequence"),
            "opening_theory_played_learning": caption_facts.get("opening_theory_played_learning"),
            "opening_theory_top_move_san": caption_facts.get("opening_theory_top_move_san"),
            "opening_theory_top_move_idea": caption_facts.get("opening_theory_top_move_idea"),

            "shape_pattern_name": (shape_pattern_record or {}).get("pattern_name") or "",
            "shape_pattern_desc": (shape_pattern_record or {}).get("pattern_desc") or "",
            "shape_pattern_id": sp_id,

            "principle_cue": principle_cue or "",
            "principle_id_used": principle_id_used or "unknown",

            "board_state_clause": caption_facts.get("board_state_clause"),

            # "You walked away from your own guard" -- R_PROMOTED_basic_mistake
            # has a `with_abandoned_guard` variant and this dict is a whitelist,
            # so without these six keys its predicate can never be true and the
            # variant is unreachable. That is exactly how Mohit's own e5 card
            # stayed generic: the facts were present and verified on the board,
            # R12 had a clause for them, and his card does not render through
            # R12 at all -- with its real move history it goes
            # R_TIER2_center -> R_PROMOTED_basic_mistake and read "e5 is a
            # mistake. a6 was better. Opening moves earn their keep by
            # controlling the center..." A true sentence about nothing in that
            # position.
            "abandoned_guard_shape": caption_facts.get("abandoned_guard_shape"),
            "abandoned_guard_piece": caption_facts.get("abandoned_guard_piece"),
            "abandoned_guard_square": caption_facts.get("abandoned_guard_square"),
            "abandoned_guard_verb": caption_facts.get("abandoned_guard_verb"),
            "abandoned_lost_piece": caption_facts.get("abandoned_lost_piece"),
            "abandoned_lost_square": caption_facts.get("abandoned_lost_square"),
            "abandoned_taken_san": caption_facts.get("abandoned_taken_san"),

            "blocked_pawn_file": caption_facts.get("blocked_pawn_file"),
            "blocked_pawn_square": caption_facts.get("blocked_pawn_square"),
            "blocked_pawn_would_support": caption_facts.get("blocked_pawn_would_support"),

            "curriculum_deviation_clause": caption_facts.get("curriculum_deviation_clause"),
            "curriculum_expected_move": caption_facts.get("curriculum_expected_move"),
            "curriculum_opening_name": caption_facts.get("curriculum_opening_name"),

            "user_is_winning": caption_facts.get("user_is_winning"),
            "user_is_losing": caption_facts.get("user_is_losing"),
            "walked_into_mate": caption_facts.get("walked_into_mate"),
        }
        promoted_text, promoted_source = _dispatch_promotion(promotion_facts)
        if promoted_text:
            prev_rule = caption_payload.get("rule_name") or "R_FALLBACK"
            caption_payload["caption"] = promoted_text
            caption_payload["rule_name"] = f"{prev_rule}→{promoted_source}"
    except Exception as _promote_exc:
        logger.info(
            f"[content_promotion] move {full_move_number} "
            f"{move_san} failed: {_promote_exc}"
        )


def inject_eval_trajectory_facts(
    caption_facts: Dict[str, Any],
    *,
    move_evaluations: Optional[List[Dict[str, Any]]],
    current_move_number: Optional[int],
    user_color: str,
    is_user: bool,
    cp_loss: int,
) -> None:
    """A10: eval-trajectory detection.

    Mohit "until the final goal" 2026-05-26. Extracted verbatim from
    game_decryption_v5_service.py lines 3461-3478.

    When the user was already losing BEFORE this move, set
    position_was_already_losing + losing_since_move so R12 caption
    can say "you were already in trouble" instead of attributing the
    loss to this move.

    Gate (V5 inline): is_user AND cp_loss >= 100.

    Needs the game's full move_evaluations list. For PWC the list is
    typically not available on a per-session basis — pass None /
    empty and the helper silently no-ops (the inner detector returns
    empty when move_evaluations is empty).

    MUTATES caption_facts in place.
    """
    if not (is_user and (cp_loss or 0) >= 100):
        return
    if not move_evaluations:
        return
    try:
        from services.eval_trajectory import detect_trajectory
        _user_is_white = (user_color or "").lower() == "white"
        _traj = detect_trajectory(
            move_evaluations=move_evaluations,
            current_move_number=current_move_number,
            user_is_white=_user_is_white,
        )
        if _traj.get("position_was_already_losing"):
            caption_facts["position_was_already_losing"] = True
            lsm = _traj.get("losing_since_move")
            if lsm is not None:
                caption_facts["losing_since_move"] = lsm
    except Exception:
        pass


def _fen_after(moves_san: Sequence[str]) -> str:
    """The position after these moves from the normal start."""
    board = chess.Board()
    for san in moves_san:
        board.push_san(san)
    return board.fen()


def inject_curriculum_deviation_facts(
    caption_facts: Dict[str, Any],
    *,
    move_history_san_excl_current: List[str],
    move_san: str,
    user_color: str,
    is_user: bool,
    cp_loss: int,
    full_move_number: Optional[int],
    fen_before: Optional[str] = None,
    best_move: Optional[str] = None,
) -> None:
    """A11: curriculum-deviation detection.

    Mohit "until the final goal" 2026-05-26. Extracted verbatim from
    game_decryption_v5_service.py lines 3494-3547.

    Walks the opening_curriculum_engine trees that match the user's
    color. When the user is IN a curated opening (history walked the
    main line / variation) and deviates from the expected next move,
    surface the tree's hand-authored wrong_feedback +
    curriculum_expected_move + curriculum_opening_name.

    Gate (V5 inline): is_user AND cp_loss >= 30 AND full_move_number <= 20.

    Only the part of the note that is about this card ships (R152,
    services/opening_note.py): one better move per card, and nothing about a
    move nobody played. `best_move` is the move the card calls better.

    Inputs:
      move_history_san_excl_current — move history BEFORE this move
        (caller computes cap_history[:-1] in V5; PWC sends its
        move_history_san directly).
      move_san — the move played (compared against expected_move).

    MUTATES caption_facts in place.
    """
    if not (is_user and (cp_loss or 0) >= 30):
        return
    if not full_move_number or full_move_number > 20:
        return
    # An empty history past move 1 is not an opening, it is a caller that did
    # not pass one. Every curriculum tree is in book at the root, so without
    # the moves this matches the FIRST tree of the right colour and lectures
    # the player about an opening they are not playing.
    #
    # Found 2026-10-21 on a move-5 position with no e-pawns left on the board,
    # which drew "e5 meets White head on. c5, c6 and e6 are all good and
    # popular replies, but they are the Sicilian, the Caro-Kann and the
    # French." -- from the Italian tree's root node. It was my own harness
    # passing [], and the lecture is the longest thing on that card.
    if full_move_number > 1 and not move_history_san_excl_current:
        return
    try:
        from services.opening_curriculum_engine import (
            get_opening_guidance,
            _load_curriculum as _load_curr,
        )
        from services.opening_note import note_for_this_card
        _user_color_norm = (user_color or "white").lower()
        _best_dev = None
        _curr_data = _load_curr()
        _candidate_openings = [
            _ok for _ok, _ent in _curr_data.items()
            if (_ent.get("color") or "").lower() == _user_color_norm
        ]
        for _ok in _candidate_openings:
            try:
                _g = get_opening_guidance(
                    _ok, list(move_history_san_excl_current), _user_color_norm,
                )
            except Exception:
                continue
            if not _g or not _g.get("is_in_book"):
                continue
            _exp = _g.get("expected_move")
            if not _exp:
                continue
            if _exp != move_san:
                _wrong = note_for_this_card(
                    _g.get("wrong_feedback"),
                    fen_before=fen_before or _fen_after(move_history_san_excl_current),
                    played_san=move_san, book_san=_exp, better_san=best_move)
                if _wrong:
                    _best_dev = {
                        "expected": _exp,
                        "wrong": _wrong,
                        "opening": _g.get("position_name") or _ok,
                    }
                    break
                caption_facts["curriculum_note_left_out"] = True
        if _best_dev:
            caption_facts["curriculum_deviation_clause"] = _best_dev["wrong"]
            caption_facts["curriculum_expected_move"] = _best_dev["expected"]
            caption_facts["curriculum_opening_name"] = _best_dev["opening"]
    except Exception:
        pass


def inject_blocked_pawn_facts(
    caption_facts: Dict[str, Any],
    *,
    fen_before: str,
    played_san: str,
    best_move: Optional[str],
    full_move_number: Optional[int],
    is_user: bool,
    cp_loss: int,
) -> None:
    """A12: blocked-own-pawn principle detector.

    Mohit "until the final goal" 2026-05-26. Extracted verbatim from
    game_decryption_v5_service.py lines 3557-3579.

    When engine's best move was a pawn push to square X but user
    played a non-pawn piece move to that same X, the user blocked
    their own pawn's advance — surface as a named principle violation.

    Gate (V5 inline): is_user AND best_move AND best_move != move_san
                      AND cp_loss >= 30.

    MUTATES caption_facts in place.
    """
    if not (is_user and best_move and best_move != played_san and (cp_loss or 0) >= 30):
        return
    try:
        from services.principle_blocked_pawn import detect_blocked_pawn
        _bp = detect_blocked_pawn(
            fen_before=fen_before,
            played_san=played_san,
            best_move_san=best_move,
            move_number=full_move_number or 0,
            cp_loss=cp_loss or 0,
        )
        if _bp:
            caption_facts["blocked_pawn_file"] = _bp.get("pawn_file")
            caption_facts["blocked_pawn_square"] = _bp.get("blocked_square")
            _ws = _bp.get("would_support") or []
            if _ws:
                caption_facts["blocked_pawn_would_support"] = _ws[0]
            _wp = _bp.get("would_prepare") or []
            if _wp:
                caption_facts["blocked_pawn_would_prepare"] = _wp[0]
    except Exception:
        pass


def inject_practical_severity_facts(
    caption_facts: Dict[str, Any],
    practical: PracticalSeverity,
) -> None:
    """Stamp the six practical-severity fields into caption_facts.

    Mirrors the v99 wiring (game_decryption_v5_service.py lines
    3336-3341): the JSON predicate engine (R12_blunder.json
    severity_tiers, select_variant rules) reads these from
    caption_facts. Without injection the v96-v99 tone-softening is
    dead code.

    PWC currently doesn't do this injection — live_v5_teaching
    skips the V5 wiring layer. When the pipeline is fully extracted
    and PWC calls compute_caption_facts(), this helper guarantees
    R12 + R_PROMOTED softening reach live coaching too.

    MUTATES caption_facts in place. No return.
    """
    caption_facts["severity_practical"] = practical.practical_tier
    caption_facts["severity_canonical"] = practical.canonical_tier
    caption_facts["mover_state_before"] = practical.state_before
    caption_facts["mover_state_after"] = practical.state_after
    caption_facts["stayed_winning"] = practical.stayed_winning
    caption_facts["decisiveness_changed"] = practical.decisiveness_changed


# ────────────────────────────────────────────────────────────────────
# PIPELINE ENTRY POINT
# ────────────────────────────────────────────────────────────────────

# Distilled-caption rollout flag (default OFF). When "1"/"true", the caption TEXT is
# replaced by the validated distilled-template render (services.distilled_caption_service)
# when available; otherwise the existing R12 cascade caption is kept. Flip per env on the
# server for a flag-gated rollout (off -> 10% -> 100%). See docs/caption_distillation_*.md.
_DISTILLED_CAPTIONS_ENABLED = os.environ.get("DISTILLED_CAPTIONS_ENABLED", "0") not in ("0", "false", "False", "")
_CAUSAL_PERSONAL_CAPTIONS_ENABLED = os.environ.get(
    "CAUSAL_PERSONAL_CAPTIONS_ENABLED", "0"
) not in ("0", "false", "False", "")


# ── A coverage net may not overwrite teaching ────────────────────────
#
# The distilled layer runs LAST, after the rule cascade has already chosen
# a caption, and it replaces the TEXT and the rule_name. Its own docstring
# calls it a coverage net ("91% coverage"), but measured over 60 games /
# 3,303 cards with the flag forced both ways (prod runs it ON):
#
#   overrides                              2,164 (65.5% of all cards)
#     filled a card the rules left SILENT       0
#     overwrote text the rules had written  2,158 (99.7%)
#     replaced text with an EMPTY caption       6
#
# So it never does the job it is named for. Most of the rewording is fine
# or better for a 600-1500 reader, but 246 cards (11.4% of overrides) lost
# something the templates structurally cannot carry:
#
#   named motif (fork/pin/skewer/...)   lost 87, gained  3
#   opening name                        lost 96, gained 29
#   why-clause on the better move       lost 40, gained  3
#   mate / winning-by-force verdict     lost 18, gained  1
#
# The worst single case: a mate card ("Opp is winning by force. Before
# moving, calculate every enemy check to the end.") became "Raxe3+ takes
# your knight, but your king can take back - an even trade." The student
# is being mated and the card tells them material is level.
#
# This is a precedence bug, not a quality bug. A fixed-sentence template
# cannot name THIS fork or THIS opening, so it must abstain when the
# caption in hand already does, and must never trade text for silence.
# Mohit's standing rules: never silence a card; explain why the
# recommended move is good; name the opening where the lesson is the
# opening.
_DC_MOTIF_RE = _re_pb.compile(
    r"\b(fork(?:ing|s|ed)?|pin(?:ning|s|ned)?|skewer(?:ing|s|ed)?|discovered"
    r"|overload(?:ed|ing)?|trapp?(?:ed|ing))\b", _re_pb.I)
_DC_MATE_RE = _re_pb.compile(
    r"\b(mate|mating|winning by force|forced win)\b", _re_pb.I)
_DC_WHY_RE = _re_pb.compile(
    r"(was better\s*[—\-,:]\s*\w|better was [^.,]+,\s*(?:since|because)"
    r"|was better because)", _re_pb.I)
_DC_OPENING_RE = _re_pb.compile(
    r"\b([A-Z][a-z']+(?: [A-Z][a-z']+)*) (Opening|Game|Defense|Defence|Attack"
    r"|Gambit|Variation|System)\b")


_DC_SQUARE_RE = _re_pb.compile(r"\b[a-h][1-8]\b")


def _dc_about_this_board(text: str, played_san: str) -> bool:
    """True when the text names a square the played move's own SAN does not.

    A pawn move's SAN *is* a square, so a naive square test passes on
    "b6. Opp is winning by force." -- which names nothing about the
    board. Measured over 120 re-rendered games / 7,345 cards: of the 78
    cards the mate clause protected, 76 were that sentence, repeated
    down a lost game, and the replacement was often the more useful one
    ("Bxd3+ takes your pawn, but your bishop can take back"). Same for
    the never-silence rule: 156 of the cards it kept were repeats, one
    of them "Your opponent tidys up the king, keeping it safe." 25 times
    in a single game -- exactly what the decided-position gate is meant
    to silence.
    """
    own = set(_DC_SQUARE_RE.findall(played_san or ""))
    return bool(set(_DC_SQUARE_RE.findall(text or "")) - own)


def _distilled_may_replace(existing: str, new: str,
                           played_san: str = "") -> bool:
    """False when the distilled text would drop something the caption in
    hand carries. Structural, not vocabulary: each marker is a thing the
    templates have no slot for, so losing it is information loss, never a
    rewording."""
    existing = (existing or "").strip()
    new = (new or "").strip()
    if not existing:
        return True          # genuine coverage: the rules said nothing
    if not new:
        # Never trade a caption for silence -- but only a caption that is
        # about THIS board earns that. A generic line repeated down a lost
        # game is filler wearing silence's clothes, and Mohit's ruling is
        # that silence beats fake explanation.
        return not _dc_about_this_board(existing, played_san)
    _markers = (_DC_MOTIF_RE, _DC_MATE_RE, _DC_WHY_RE, _DC_OPENING_RE)
    for rx in _markers:
        if rx.search(existing) and not rx.search(new):
            # A mate VERDICT is not teaching. "Opp is winning by force.
            # Before moving, calculate every enemy check to the end."
            # says nothing about the position and repeats on every move of
            # a lost game; 76 of the 78 cards this clause saved were that
            # sentence. A mate claim that names a square is real and still
            # protected. The motif and opening markers need no such test:
            # the named fork and the named opening ARE the transferable
            # lesson, and all 185 motif cards named a real square anyway.
            if rx is _DC_MATE_RE and not _dc_about_this_board(
                    existing, played_san):
                continue
            return False
    # A square is the cheapest proof that a sentence is about THIS board
    # rather than any board -- the decided-position gate below already
    # judges a stripped caption that way. Measured over the same 60 games:
    # 318 of 1,857 overwrites (17.1%) replaced a caption that named a
    # square with one that named none, and `distilled:good_was_best` is
    # the largest stored rule in the corpus (4,422 cards) while saying
    # only "X is the best move in this position":
    #
    #   "Qh5+ -- check, and attacks the pawn on h7 too. You attack h7
    #    more often than they defend it. That is how a weak pawn falls."
    #                   became
    #   "Qh5+ is the best move in this position."
    #
    # Exempt a replacement that pays for the square by GAINING one of the
    # markers above: "Nf6 -- controls d5, e4" -> "Indian Defense setup.
    # Black delays committing pawns to the centre" is an upgrade, and
    # blocking it to save a square would cost real teaching.
    if _DC_SQUARE_RE.search(existing) and not _DC_SQUARE_RE.search(new):
        if not any(rx.search(new) and not rx.search(existing)
                   for rx in _markers):
            return False
    return True


_SALVAGE_SPLIT_RE = _re_pb.compile(r"(?<=[.!?])\s+")

# "X was better — <Capitalised sentence>" is a broken join. The em-dash slot
# promises a reason for the move just named and expects a lower-case verb
# phrase ("it defends the pawn on f2"); some why-variants are standalone
# sentences, which renders:
#
#   "Bc7 was better — This spot got hard a few moves ago, around move 12."
#
# The dash promises a why and delivers a topic change. 23 of 1127 flagged
# mistakes in one user's corpus shipped this shape. A SAN after the dash is
# fine and common ("— Kh2 lets Qh5+ come in with check"), so SAN tokens are
# excluded. 2026-09-06.
_DASH_BEFORE_SENTENCE_RE = _re_pb.compile(
    r"\s+[—–]\s+(?=(?!(?:O-O(?:-O)?|[KQRBN][a-h]?[1-8]?x?[a-h][1-8])\b)[A-Z][a-z]{2,})")


def _repair_dash_before_sentence(text: str) -> str:
    """Turn a dash that introduces a full sentence into a full stop."""
    if not text:
        return text
    return _DASH_BEFORE_SENTENCE_RE.sub(". ", text)


# Verdict without evidence. R12 already refuses to assert on this exact shape —
# its trigger note: "User-side low-cp moves stay silent via suppression
# (mover_is_user:true + why_clause:absent + cp_loss<250)". The fallback paths
# (R_PROMOTED_basic_mistake, R16_board_state_fallback, HELD_FLOOR) never got
# that rule, so 362 captions in one user's corpus still announced "X is a
# mistake" with no reason attached — 70% of them at cp 100-199. Telling a
# 1000-1300 player they blundered and then going quiet is worse than not
# calling it a blunder.
#
# Same threshold as R12 on purpose (feedback_single_source_of_truth): this is
# not a new judgement about what counts as a mistake, it is the existing one
# applied where it was missing. Above the bar the verdict stays — a real
# blunder must be named even when we cannot explain it.
_VERDICT_NO_EVIDENCE_CP = 250
_VERDICT_RE = _re_pb.compile(
    r"\bis (?:a|an) (?:major blunder|serious mistake|mistake|inaccuracy)\b",
    _re_pb.IGNORECASE)


# Only the hollow TEMPLATE shape may be softened. The consequence check below
# is a keyword list, and prose captions explain in words it does not contain -
# "Nxf7 is a mistake — you moved your knight away from defending e4" earns its
# verdict without matching a single keyword. Softening that produced "Nxf7 is
# playable — you moved your knight away from defending e4", which calls the
# move fine and then explains why it isn't. Shipped 2026-09-07, caught the same
# day by reading the softened output.
#
# So the rule is inverted: soften only when the caption is demonstrably the
# hollow shape (verdict + "X was better" + optional principle), never merely
# when no keyword matched. Cut taken from the corpus - softened template
# captions ran 46-160 chars (median 133) while every wrongly-softened prose
# caption ran 217-402.
_VERDICT_SOFTEN_MAX_CHARS = 180
_VERDICT_SOFTEN_MAX_SENTENCES = 3


def _soften_verdict_without_evidence(text: str, *, mover_is_user: bool,
                                     cp_loss: int) -> str:
    """Drop the mistake verdict when nothing in the caption justifies it."""
    if not text or not mover_is_user:
        return text
    if abs(int(cp_loss or 0)) >= _VERDICT_NO_EVIDENCE_CP:
        return text
    if not _VERDICT_RE.search(text):
        return text
    # A caption that names a consequence HAS justified its verdict.
    if _SALVAGE_CONTENT_RE.search(text):
        return text
    # Anything longer or more elaborate than the hollow template is presumed to
    # be explaining itself in prose the keyword list cannot see. Leave it alone:
    # a verdict wrongly kept is a smaller harm than a verdict wrongly removed
    # from a caption that goes on to justify it.
    if len(text) > _VERDICT_SOFTEN_MAX_CHARS:
        return text
    if len([s for s in _SALVAGE_SPLIT_RE.split(text.strip()) if s.strip()]) > \
            _VERDICT_SOFTEN_MAX_SENTENCES:
        return text
    # The verdict STAYS. Measured over all 838 analysed games: 660 of 4,018
    # of Mohit's moves at 100cp+ (16.4%) were rendered "is playable" --
    # including "Qb4 is playable -- you moved your queen away from defending
    # c2", where the caption carries its own evidence and the keyword test
    # missed it.
    #
    # Mohit: "how can we get the chess wrong, we are completely backed by
    # stockfish there is no way we can go wrong at all." We did not get the
    # chess wrong. On his Rf3 card Stockfish said -210cp and handed us the
    # refutation (Qe2 Rf1 Rhd8 Rd3 Rxd3); this line overruled it because OUR
    # rules found nothing to say, which reports our ignorance to him as a
    # fact about the position. That is worse than saying less.
    #
    # Trust order: the engine's verdict is the most certain thing we own and
    # the explanation is the least, so the explanation is what goes.
    return text

# A salvaged caption has to still teach. A lone verdict ("Qf6 is a mistake.")
# or a bare principle carries no board content, so it is not worth keeping over
# the deterministic floor — the floor at least names the stronger move.
_SALVAGE_CONTENT_RE = _re_pb.compile(
    r"\b(lets|loses to|drops|hangs|leaves|allows|walks into|wins|attacks|"
    r"defends|traps|captures|forks|pins|threatens|recaptures|undefended)\b",
    _re_pb.IGNORECASE)


def _salvage_verified_sentences(text: str, verify_fn) -> str:
    """Keep the sentences of `text` that pass `verify_fn`; drop the rest.

    Returns "" when nothing worth shipping survives, in which case the caller
    falls through to the deterministic floor as before.

    This exists because the claim verifier is a whole-caption gate: a single
    false clause discards the true ones with it. Salvage is strictly
    truth-preserving — every surviving sentence individually passed the same
    verifier, and the rejoined text is verified again before it is returned.
    """
    if not text or not text.strip():
        return ""
    sentences = [s.strip() for s in _SALVAGE_SPLIT_RE.split(text.strip()) if s.strip()]
    if len(sentences) < 2:
        return ""  # nothing to salvage from a single failing sentence

    kept = [s for s in sentences if not verify_fn(s)]
    if not kept or len(kept) == len(sentences):
        # len(kept) == len(sentences) means every sentence passes alone but the
        # whole fails — a cross-sentence contradiction. Do not ship that.
        return ""

    if not any(_SALVAGE_CONTENT_RE.search(s) for s in kept):
        return ""

    joined = " ".join(kept)
    if verify_fn(joined):
        return ""
    return joined


def _normalize_san_for_match(san: Optional[str]) -> str:
    """Compare SAN ignoring check/mate marks so b4 matches b4+."""
    return str(san or "").replace("+", "").replace("#", "").replace(
        "!", "").replace("?", "").strip()


def _check_attack_arrows(
    board_before: Optional[chess.Board],
    best_move_uci: Optional[str],
    engine_line: Optional[Sequence[str]] = None,
) -> List[Dict[str, str]]:
    """Draw the two-attackers-plus-check picture, or nothing.

    Mohit 2026-09-17, on fb_1c52480b2e9b: "it should draw a line from Qa5 to
    [the] bishop and our bishop to [the] bishop and a queen checking the king,
    so it's easy." The words for that move ("gives check and wins the bishop
    on e5") name the fact; the board is what makes the geometry obvious -- two
    lines converging on one square, and a third into the king that says why
    the defender never gets a turn.

    The MOVE was always the engine's. The TARGET, until v181, was not: it was
    the best ``static_exchange_eval`` square on the after-board, and SEE does
    not count king recaptures, so a piece guarded only by the king scored as
    winnable. Mohit 2026-09-28: "it should only draw lines on stockfish backed
    move, right? that's what will make people understand the plan, right?"
    He is right, and the rule has to cover the claim as well as the move.

    Measured 2026-09-28 over 400 games / 461 cards this fired on, checking the
    arrowed square against the engine's OWN stored line:

        engine's line does take the arrowed piece      38
        engine's line never takes it                   94   (71%)
        no stored line available                      329

    and Stockfish run fresh at depth 16 on 60 of those 329 said 41 (68%) point
    at a piece it never takes either. One of the plainest: on move 13 of
    ef9f422a062d the engine plays Bxf3 Bxf3 Qxf3 Qxa1, winning the ROOK ON A1,
    while the green arrows converged on e1.

    So the target now comes from the line: the first piece our own side
    captures in it. 461 pictures become 203, every one of them the engine's
    plan rather than ours, and where both draw the target moves on 48 of 85 --
    the old square was wrong more often than right.

    Supporting arrows are legal captures, not ``attackers()`` hits: that set
    is pseudo-legal and a pinned piece put 5 undeliverable arrows on the board.
    """
    if board_before is None or not best_move_uci or not engine_line:
        return []
    try:
        move = chess.Move.from_uci(str(best_move_uci))
        if move not in board_before.legal_moves:
            return []
        mover = board_before.turn
        after = board_before.copy()
        after.push(move)
        if not after.is_check():
            return []

        # Walk the engine's line and stop at the first thing WE take.
        walk = after.copy()
        target_sq = None
        for san in engine_line:
            try:
                step = walk.parse_san(str(san))
            except (ValueError, AssertionError):
                break
            if walk.turn == mover and walk.is_capture(step):
                victim = walk.piece_at(step.to_square)
                if victim is not None and victim.piece_type != chess.KING:
                    target_sq = step.to_square
                    target_piece = victim
                    break
            walk.push(step)
        if target_sq is None:
            return []
        # The arrow is drawn on the board right after the best move, so the
        # piece it points at has to be standing there THEN. Measured
        # 2026-09-28: 61 of 203 lines capture on a square that only becomes
        # occupied later, which draws an arrow into an empty square -- the
        # same "pointing at nothing" complaint in a new disguise.
        standing = after.piece_at(target_sq)
        if (
            standing is None
            or standing.color == mover
            or standing.piece_type != target_piece.piece_type
        ):
            return []

        king_sq = after.king(not mover)
        if king_sq is None:
            return []

        arrows: List[Dict[str, str]] = [{
            "from": chess.square_name(move.to_square),
            "to": chess.square_name(target_sq),
            "color": "green",
            "teach": True,
        }]
        # The attackers that were ALREADY there are the reason the square
        # tips: one new attacker on an undefended piece is an ordinary
        # threat, a second attacker on a defended one is what wins it.
        for sq in sorted(after.attackers(mover, target_sq)):
            if sq == move.to_square or len(arrows) >= 3:
                continue
            # A pinned piece is in the attackers() set and cannot actually
            # make the capture, which is how arrows for illegal moves shipped.
            if after.is_pinned(mover, sq):
                continue
            arrows.append({
                "from": chess.square_name(sq),
                "to": chess.square_name(target_sq),
                "color": "green",
                "teach": True,
            })
        arrows.append({
            "from": chess.square_name(move.to_square),
            "to": chess.square_name(king_sq),
            "color": "red",
            "teach": True,
        })
        return arrows
    except Exception:
        return []


def _reply_attack_arrows(
    board_before: Optional[chess.Board],
    played_move: Optional[chess.Move],
    user_reply_san: Optional[str],
) -> List[Dict[str, str]]:
    """Show the reply the card recommends: the move, and what it threatens.

    On an opponent card the words are addressed to the player -- "Play d5 --
    your pawn kicks their knight on c6" -- and that reply is legal on the board
    AFTER the opponent moved, which is the board the card renders. So this is
    the one board on which the picture and the caption mean the same move.

    Mohit 2026-09-23, on an inaccuracy card that drew nothing: "did we not talk
    about inaccuracies too? Why is missing there?" The picture used to come
    from _check_attack_arrows, which requires the move to give CHECK. d5 really
    does attack the knight on c6 -- SEE 200, board-verified -- it just is not a
    check, so the card said "Play d5" and left the player to find d5 themselves.
    A check is what makes a threat unanswerable; it is not what makes it worth
    drawing.

    Right-or-silent. Every target is proved winnable by SEE on the board after
    the reply, at most two of them plus the check, and the move arrow comes
    first so the picture starts on a piece the player can see. Measured over
    500 games: 50.5% of opponent cards draw, 77% of those with just two arrows
    and never more than four.
    """
    if board_before is None or played_move is None or not user_reply_san:
        return []
    try:
        after_opp = board_before.copy()
        after_opp.push(played_move)
        reply = after_opp.parse_san(str(user_reply_san))
        after_reply = after_opp.copy()
        after_reply.push(reply)
    except Exception:
        return []

    mover = after_opp.turn
    targets: List[Tuple[int, int]] = []
    for square in after_reply.attacks(reply.to_square):
        piece = after_reply.piece_at(square)
        if not piece or piece.color == mover or piece.piece_type == chess.KING:
            continue
        # Ask the KING-AWARE evaluator. static_exchange_eval skips kings in
        # recapture sequences by convention, so a square the enemy king
        # guards reads as free: on
        # r4rk1/1bq1nppp/1p2pn2/1B1p2N1/PB1P4/8/2P2PPP/R2QR1K1 after Qd3 it
        # scored h7 at +100 and this drew a green PAYOFF arrow d3->h7, while
        # the engine line (Rfd8 a5 Nf5) never goes near h7 and the card's own
        # verdict said "neither, material 0". Mohit 2026-10-18: "why our
        # system build this arrow for plan??"
        #
        # legal_exchange_gain plays the captures out with the king included
        # and returns 0 there. SEE itself must stay as it is -- the gap
        # between the two is what test_sacrifice_line uses to recognise a
        # sacrifice -- so the fix belongs at this call, not in SEE.
        # The side to move after our reply is the opponent, and the question
        # here is "do we threaten to win it", so ask from our turn.
        try:
            _probe = after_reply.copy()
            _probe.turn = mover
            see = legal_exchange_gain(_probe, square, mover) or 0
        except (ValueError, TypeError, AssertionError):
            see = 0
        if see >= 100:
            targets.append((square, see))

    gives_check = after_reply.is_check()

    # A capture that wins material IS the point, even when the piece lands
    # somewhere that threatens nothing afterwards.
    #
    # Mohit 2026-10-05, on an opponent card reading "Bc5 leaves the bishop on
    # c5 hanging -- you can win it with bxc5" and drawing nothing at all: "also,
    # no arrow here, why the hell, i am getting angry". He is right to be. On
    # `B2k1b1r/7p/R5p1/5p2/1Pnp1B2/8/6PP/6K1 b` the reply bxc5 takes an
    # undefended bishop; the pawn then sits on c5 attacking b6 and d6, both
    # empty, and gives no check -- so every gate below failed and the card that
    # names a free piece drew no line to it.
    #
    # The old shape only ever asked "what does the reply threaten NEXT", which
    # is the right question for a quiet move and the wrong one for a capture,
    # where the material is already won on arrival.
    wins_material = False
    if after_opp.is_capture(reply):
        try:
            wins_material = legal_exchange_gain(
                after_opp, reply.to_square, mover, first_move=reply
            ) >= 100
        except (ValueError, TypeError):
            wins_material = False

    if not targets and not gives_check and not wins_material:
        return []

    # The MOVE first. _check_attack_arrows draws from the square the piece
    # lands on, which on this board is still empty -- the reply has not been
    # played. That left a line starting in mid-air and ending on the opponent's
    # piece, which is what "the arrwo shoed on opoponent queen" describes.
    arrows: List[Dict[str, str]] = [{
        "from": chess.square_name(reply.from_square),
        "to": chess.square_name(reply.to_square),
        "color": "blue",
        "teach": True,
    }]
    for square, _see in sorted(targets, key=lambda t: -t[1])[:2]:
        arrows.append({
            "from": chess.square_name(reply.to_square),
            "to": chess.square_name(square),
            "color": "green",
            "teach": True,
        })
    if gives_check:
        king_square = after_reply.king(not mover)
        if king_square is not None:
            arrows.append({
                "from": chess.square_name(reply.to_square),
                "to": chess.square_name(king_square),
                "color": "red",
                "teach": True,
            })
    seen = set()
    deduped = []
    for a in arrows:
        key = (a["from"], a["to"])
        if key in seen:
            continue
        seen.add(key)
        deduped.append(a)
    return deduped


# ─── One rule for drawing the engine's line ──────────────────────────
#
# Mohit 2026-10-06, after the fifth arrow fix in a row: "why we are not able to
# show up the full idea, do we have to do it for all positions?? i thought you
# understood the idea".
#
# He was right. This file had eight arrow builders chosen between at 22 call
# sites, four of them written that same day, each in answer to one screenshot.
# Every new card shape found another gap because the eighth builder repeated
# the first one's bug instead of sharing its logic: only winning_plan_arrows
# could follow a victim's flight, only it tracked our piece's route, only it
# refused to call a trade a win, and only _line_sequence_arrows knew that a
# sacrifice is drawn through to its recapture.
#
# His rule, which covers every case: take the engine's line from here and draw
# it to its payoff -- the move, the forced replies, and the capture or mate
# that is the point.
#
# docs/one_line_drawing_rule_scope.md carries the full reasoning and the list
# of behaviours that must not regress.

_PAYOFF_MATE = 4
_PAYOFF_RECAPTURE = 3
_PAYOFF_MATERIAL = 2
_PAYOFF_FORCING = 1


def walk_engine_line(
    board: Optional[chess.Board], line: Optional[Sequence[str]]
) -> List[tuple]:
    """Replay a SAN line from `board`, one tuple per ply.

    (ours, move, captured_piece_type, gives_check, is_mate). Stops at the first
    move that will not parse rather than discarding what already verified -- a
    Stockfish PV is legal by construction, but a truncated or mis-stored one
    should cost the tail, not the plies already proved.
    """
    if board is None or not line:
        return []
    probe = board.copy()
    us = probe.turn
    steps: List[tuple] = []
    for san in line:
        try:
            move = probe.parse_san(str(san))
        except (ValueError, AssertionError):
            break
        # En passant takes a pawn that is NOT on the destination square, so
        # piece_at(to_square) is None and the capture vanishes. Caught by
        # diffing 11,890 corpus rows against the pre-refactor snapshot: four
        # sequences lost their payoff entirely, every one of them ending in an
        # e.p. capture (h4xg3, exd6, dxc6, bxa3).
        if probe.is_en_passant(move):
            captured = chess.Piece(chess.PAWN, not probe.turn)
        else:
            captured = probe.piece_at(move.to_square) if probe.is_capture(move) else None
        gives_check = probe.gives_check(move)
        after = probe.copy()
        after.push(move)
        steps.append((
            probe.turn == us,
            move,
            captured.piece_type if captured else None,
            gives_check,
            after.is_checkmate(),
        ))
        probe.push(move)
    return steps


def find_line_payoff(
    board: Optional[chess.Board],
    steps: List[tuple],
    max_arrows: int = 5,
) -> Optional[tuple]:
    """Which ply is the point of the line, and why. (index, kind) or None.

    Ranked, because the same line can satisfy several and the strongest one is
    the lesson:

      mate       the move ends the game
      recapture  our first move gave material away on its own square and a
                 later capture of ours wins it back -- the sacrifice case,
                 where stopping at the first check showed a bishop given away
                 for a check (Mohit, the Ng5 card)
      material   our capture worth a knight or more that leaves us net ahead;
                 the net test is what stops a queen TRADE reading as winning a
                 queen (Qd3 Qxd3 Nxd3)
      forcing    a check or capture of ours, when nothing above applies
    """
    if not steps:
        return None

    for idx, (ours, _mv, _cap, _chk, is_mate) in enumerate(steps):
        if ours and is_mate:
            return (idx, _PAYOFF_MATE)

    sacrificed = False
    if board is not None and steps and steps[0][0]:
        first = steps[0][1]
        if board.is_capture(first):
            try:
                gain = legal_exchange_gain(
                    board, first.to_square, board.turn, first_move=first
                )
                sacrificed = gain is not None and gain < 0
            except (ValueError, TypeError):
                sacrificed = False
    if sacrificed:
        for idx, (ours, _mv, cap, _chk, _m) in enumerate(steps):
            if idx >= 2 and ours and cap is not None and idx <= max_arrows:
                return (idx, _PAYOFF_RECAPTURE)

    # The net test above stops a trade reading as a win, but it summed only
    # as far as the capture itself -- and the move that pays for a capture is
    # the one AFTER it. Mohit's Bd3 card: Qa1+ Qd1 Qxd1+ Kxd1 Nxf2+ Ke1 Nxh1.
    # The old pass took the biggest victim, the queen on d1 (900), netted
    # +900 over the first three plies and called the queen TRADE the payoff --
    # Kxd1 takes it straight back one ply later and was never counted. The
    # card then drew three arrows ending dark-red on a trade, and the real
    # point, Nxh1 winning the rook, was off the end of the picture.
    #
    # So: judge every one of our captures by the net material AFTER the reply
    # that answers it, and keep the one that actually leaves us ahead -- not
    # the one that grabs the biggest piece. Same correction the fork-finder
    # needed an hour earlier, where "first capture" picked that same Qxd1+.
    best_idx = None
    best_net = 0
    for idx, (ours, _mv, cap, _chk, _m) in enumerate(steps):
        if not ours or cap is None:
            continue
        # "a knight or more", which is what the docstring above has always
        # claimed this measures -- but PIECE_VALUE_CP prices a knight AND a
        # bishop at 300, so a literal 320 excluded both of the pieces the
        # sentence names. Only a rook or a queen could ever be a payoff.
        #
        # Mohit 2026-10-21, on the restored Kd1 card: "the payoff here was
        # only at the knight itself, why did it add extra arrows and moves?"
        # Exactly that. Qa1+ forks the king and the knight, Qxd4 collects it
        # at index 2 -- and because a knight could not qualify, the chooser
        # had to reach to index 6 to find a queen, drawing seven arrows
        # through a queen trade when the lesson was three arrows long.
        #
        # The net test below is what actually stops a trade reading as a win,
        # and it is unchanged: a knight grabbed and recaptured nets 0 and
        # still fails. This only lets the piece the docstring names in.
        if PIECE_VALUE_CP.get(cap, 0) < PIECE_VALUE_CP[chess.KNIGHT]:
            continue
        net = 0
        # include the opponent's answer to this capture, when the line has one
        for o2, _m2, cap2, _c2, _mm2 in steps[: idx + 2]:
            if cap2 is None:
                continue
            value = PIECE_VALUE_CP.get(cap2, 0)
            net += value if o2 else -value
        if net > best_net:
            best_idx, best_net = idx, net
    if best_idx is not None and best_net >= 300:
        return (best_idx, _PAYOFF_MATERIAL)

    for idx, (ours, _mv, cap, chk, _m) in enumerate(steps):
        if idx >= 2 and ours and (cap is not None or chk):
            return (idx, _PAYOFF_FORCING)
    return None


def _line_sequence_arrows(
    board_after_opp: Optional[chess.Board],
    pv: Optional[List[str]],
    # 5 -> 8 so a payoff inside the stored line can actually be drawn.
    # `payoff >= max_arrows` hands the whole picture back, so on Mohit's
    # Bd3 card -- payoff at index 6, Nxh1 winning the rook -- the budget,
    # not the chooser, was the last thing standing between him and the
    # fork. Measured over 1,200 games / 10,019 user-mistake lines: the
    # payoff sits at index 0 or 2 on 4,024 of the 4,037 that have one, so
    # this costs almost nothing in clutter (5 extra lines drawn at 10
    # arrows vs 5) and buys the deep tail that 12-ply re-analysis keeps
    # making bigger. The old complaint behind a small budget -- "what is
    # this arrow??" on five quiet moves -- is already answered by the
    # `payoff is None -> return []` guard above: a long line is only ever
    # drawn when it ENDS in a real payoff.
    max_arrows: int = 8,
    *,
    line_is_ours: bool = True,
) -> List[Dict[str, str]]:
    """Draw the whole idea when the point of the move lands two moves later.

    Mohit 2026-09-26, on a card where the knight move and the rook that wins
    the bishop were never connected: "could have also drawn a line between
    rook and bishop, as rook takes it up... i would love to do that for moves
    that shows the complete line."

    The position: white knight on d5 blocks white's own rook on d1, and
    Black's bishop on d6 is undefended. Nf6+ forces gxf6, the knight leaves
    d5, and NOW Rxd6 wins the bishop. Engine best, +411. The old picture drew
    what the knight attacks from f6, which is true and is not the point.

    Colours carry the sequence, which is Mohit's second suggestion and the
    thing that makes this honest:

        blue      your move
        paleGrey  their forced reply
        green     your payoff -- the capture the whole line was for

    `line_is_ours=False` says the plan belongs to the OPPONENT, which is what
    a user punishment card is: you played a bad move, now they carry out an
    idea against you. Then the roles invert and so must the paint --

        red       their move -- the threat being carried out
        paleGrey  your forced reply
        darkred   their payoff -- the material you lose

    This is not cosmetic. `us` below is read off the board handed in, and the
    user-side caller hands in the board AFTER the played move, where the
    OPPONENT is to move. So `us` resolved to the opponent and every arrow on a
    user punishment card came out inverted: their moves painted in "your move"
    blue, your forced replies in "their reply" grey, and -- the part that
    actually misinforms -- their winning capture painted in "your payoff"
    green. Measured over 400 games: 61 of 61 user punishment cards that drew a
    sequence were inverted, and all 61 drew that green. The opponent-card
    callers and the sacrifice path hand in a board where WE are to move and
    were always right, which is why this survived: the same builder was
    correct on the 50 sacrifice-path cards sitting next to the 61 broken ones.

    Found by smartchesscoach-f8 on game 413fcce2 move 8, reading the colours
    off the board and noticing the green arrow was Black winning White's pawn
    on a card where Mohit is White.

    Drawing the reply matters. Without it the rook arrow describes a path
    that is BLOCKED on the board in front of the player, by their own knight,
    and a picture that is only true two plies from now is the exact bug this
    file spent 2026-09-22 removing. With the reply drawn, the three arrows
    read as an order of events rather than a claim about the current board.

    Fires only when the payoff is DELAYED. Measured over 198 opponent-mistake
    cards carrying a 3+ ply line: 78 win material on our very first move and
    are already drawn correctly by the single-move builders, 48 have the
    delayed shape this is for, and 72 never capture at all.
    """
    if board_after_opp is None or not pv:
        return []

    # The walk and the payoff choice now live in one place, shared with every
    # other line-drawing builder. See the note above walk_engine_line.
    _steps = walk_engine_line(board_after_opp, pv)
    if not _steps:
        return []
    # `us` is still needed below, for the sacrifice test. Dropping it when the
    # walk moved out is exactly the undefined-name slip this file warns about
    # three functions up, and it cost 8 tests.
    us = board_after_opp.turn
    steps: List[tuple] = [
        (ours, chess.square_name(mv.from_square), chess.square_name(mv.to_square),
         cap is not None, chk)
        for ours, mv, cap, chk, _mate in _steps
    ]
    # USE the shared chooser instead of a second, weaker copy of it.
    #
    # The note above says the payoff choice "lives in one place". It did not:
    # this function kept its own loop, and that loop took the FIRST capture by
    # the plan's owner. On Mohit's Bd3 card the first capture is Qxd1+, a
    # queen trade that Kxd1 answers one ply later, so the picture ended
    # dark-red on a trade and the real point -- Nxf2+ forking king and rook,
    # then Nxh1 -- was never drawn. find_line_payoff already ranks mate >
    # recapture > net material > forcing and nets out the reply, which is
    # exactly what this was missing, so the local copy is gone.
    _found = find_line_payoff(board_after_opp, _steps, max_arrows)
    payoff = _found[0] if _found else None

    # Nothing to show, or the single-move builders already say it.
    #
    # And nothing to show when the payoff is past the arrow budget. The note
    # inside the sacrifice branch above describes this failure already --
    # "truncated mid-line and ended on THEIR move with no payoff at all" --
    # but the guard it added only covered sacrifices. Everywhere else a long
    # line could still draw its first `max_arrows` steps and simply never
    # reach the green.
    #
    # It stayed invisible while 85% of stored lines were 4 plies: a payoff at
    # step 8 was never FOUND, so this returned nothing and the single-move
    # builders drew instead. Re-analysing at 12 plies made it live, and Mohit
    # saw it the same hour, on move 5 of 413fcce2 -- opponent castles, the
    # engine answers d4 Be7 Re1 d6 h3, and the card drew all five of those
    # quiet moves with no point at the end of them: "what is this arrow??"
    #
    # Half a plan whose payoff cannot be shown is worse than the single honest
    # arrow it displaces, so hand it back.
    #
    # Unless an EARLIER payoff fits. Mohit 2026-10-21 on move 21 Kd1 of
    # 8c491e16: "i clearly remember it was drawn before but our code changes,
    # somehow removed it". He was right, and a worktree at 8dc27745^ proved
    # it -- that card used to draw three arrows, a3->a1, d1->e2 and a darkred
    # a1->d4, which is exactly the fork: Qa1+ hits the king on d1 and the
    # knight on d4, and Qxd4 collects it.
    #
    # What changed is not the chooser's taste but its reach. Re-analysis at 12
    # plies made the line long enough that `find_line_payoff` could see a
    # BIGGER prize further out -- Nxh1 at index 10, winning a rook, net +600
    # against the fork's +300 -- and it ranks by net, so it chose index 10.
    # That sits past the 8-arrow budget, this guard fired, and a card that had
    # a perfectly drawable fork at index 2 drew nothing at all.
    #
    # So: when the best payoff in the whole line is out of reach, ask the same
    # chooser what the best payoff INSIDE the budget is, and draw that. The
    # ranking from 8dc27745 is untouched -- mate > recapture > material > forcing,
    # and net-after-the-reply still stops a trade reading as a win -- it just
    # no longer throws the picture away when the winner it liked best is off
    # the end of it. Silence is the one answer that teaches nothing.
    if payoff is not None and payoff >= max_arrows:
        _in_budget = find_line_payoff(board_after_opp, _steps[:max_arrows], max_arrows)
        payoff = _in_budget[0] if _in_budget else None

    if payoff is None or payoff < 2 or payoff >= max_arrows:
        return []

    arrows: List[Dict[str, str]] = []
    for idx, (ours, frm, to, _cap, _chk) in enumerate(steps[: payoff + 1]):
        if len(arrows) >= max_arrows:
            break
        if ours:
            if line_is_ours:
                colour = "green" if idx == payoff else "blue"
            else:
                # `ours` here means "the side whose plan this is", which when
                # line_is_ours is False is the opponent. "darkred" degrades to
                # chessground's plain red off the engine-line panel, because
                # chessgroundBrushFor tests palered before red.
                colour = "darkred" if idx == payoff else "red"
        else:
            colour = "palegrey"
        arrows.append({"from": frm, "to": to, "color": colour, "teach": True})
    return arrows


def winning_plan_arrows(
    board_before: Optional[chess.Board],
    best_move_uci: Optional[str],
    pv_after_best: Optional[Sequence[str]] = None,
    max_arrows: int = 5,
) -> List[Dict[str, str]]:
    """The whole idea: our move, the piece running, and us taking it anyway.

    Mohit 2026-10-06: "for a 1000, he couldn't really see Be5 attacking rook,
    but rook can move right? and then white bishop traps him, so i want to show
    the complete idea with arrow... the idea is to really find a move in
    stockfish line that actually takes up the bigger piece".

    Exactly so. "Be5 attacks the rook" is useless on its own, because the rook
    moves. The lesson is the chase:

        Be5    f4->e5   blue       our move
        ...Rg8 h8->g8   palegrey   the rook runs
        ...Rg7 g8->g7   palegrey   and runs again
        Bxg7   e5->g7   green      the same bishop takes it anyway

    _line_sequence_arrows cannot tell this story. It takes the FIRST of our
    captures, which here is Bxe6 winning a pawn at step four, and with a
    four-arrow budget it truncates before the green one and ends on their move.
    So this picks the capture of the most VALUABLE piece, then follows that
    piece backwards through the line to show where it fled from -- the moves in
    between that are about other material are dropped, because they are not the
    idea.

    Right-or-silent: every arrow is a move the engine's own line plays, and the
    payoff must be worth a knight or more, or the chase is not worth four
    arrows.
    """
    if board_before is None or not best_move_uci or not pv_after_best:
        return []
    try:
        board = board_before.copy()
        first = chess.Move.from_uci(str(best_move_uci))
        if first not in board.legal_moves:
            return []
    except (ValueError, AssertionError):
        return []

    us = board.turn
    moves: List[tuple] = []          # (ours, move, captured_type)
    board.push(first)
    moves.append((True, first, None))
    for san in list(pv_after_best):
        try:
            mv = board.parse_san(str(san))
        except (ValueError, AssertionError):
            break
        captured = board.piece_at(mv.to_square) if board.is_capture(mv) else None
        moves.append((board.turn == us, mv, captured.piece_type if captured else None))
        board.push(mv)

    # Our richest capture in the line. "Bigger piece" is the whole point, so a
    # pawn grab on the way does not qualify as the payoff.
    payoff_idx = None
    payoff_value = 0
    for idx, (ours, _mv, captured_type) in enumerate(moves):
        if not ours or captured_type is None:
            continue
        value = PIECE_VALUE_CP.get(captured_type, 0)
        if value >= 320 and value > payoff_value:
            payoff_idx, payoff_value = idx, value
    if payoff_idx is None:
        return []

    # The capture has to leave us AHEAD, not merely even. A recapture looks
    # identical to a win when you only read the piece that came off the board.
    #
    # Found by inspecting the corpus rather than being told: on
    # `5rk1/1pp3p1/3qp2p/p3p3/P3Pn2/N1P2NPP/1PQ2B2/6K1 b` the line is
    # Qd3 Qxd3 Nxd3 -- a queen TRADE. Nxd3 takes a queen, cleared the 320
    # threshold, and the picture would have said "play Qd3 and win the queen"
    # about an even swap. That is the claim this file spent v184 removing from
    # the sentences; it has no business arriving in the arrows.
    net = 0
    for ours, _mv, captured_type in moves[: payoff_idx + 1]:
        if captured_type is None:
            continue
        value = PIECE_VALUE_CP.get(captured_type, 0)
        net += value if ours else -value
    if net < 300:
        return []

    # Follow the victim backwards: whoever stood on the captured square got
    # there from somewhere, and that flight is the half a 1000-rated player
    # cannot see from a single arrow. Record where it stood at each ply so the
    # hunters can be matched against it.
    victim_square = moves[payoff_idx][1].to_square
    flight_idx: Dict[int, int] = {}          # move index -> nothing, just a set
    stood_at: Dict[int, int] = {}            # move index -> victim square then
    for idx in range(payoff_idx - 1, 0, -1):
        ours, mv, _captured = moves[idx]
        stood_at[idx] = victim_square
        if ours or mv.to_square != victim_square:
            continue
        flight_idx[idx] = 1
        victim_square = mv.from_square
    stood_at[0] = victim_square

    # Our moves that HUNT it. Mohit 2026-10-06, looking at the rendered card:
    # "a8 bishop is missing, the arrow is missing there". He is right and it is
    # the mechanism, not a detail: after Be5 Rg8, it is Bd5 -- the OTHER bishop,
    # from a8 -- that attacks g8 through e6 and f7 and forces the rook to run
    # again to g7, where the first bishop takes it. Two bishops cornering a
    # rook. Drawing only the victim's flight and our first and last moves shows
    # the rook running for no visible reason.
    hunter_idx: Dict[int, int] = {}
    board_at = board_before.copy()
    board_at.push(first)
    for idx in range(1, payoff_idx):
        ours, mv, _captured = moves[idx]
        target = stood_at.get(idx)
        if ours and target is not None:
            probe = board_at.copy()
            probe.push(mv)
            if target in probe.attacks(mv.to_square):
                hunter_idx[idx] = 1
        board_at.push(mv)

    # Our own piece's ROUTE to the square it strikes from. Mohit 2026-10-06,
    # pointing at a green arrow that began on an empty square: "why this
    # arrow?". On Q7/p4ppk/7p/8/1P1P1KP1/Pb3P2/8/6q1 b the line is
    # g5+ Ke4 Qc1 f4 Qh1+ Ke3 gxf4+ Kxf4 Qxa8 -- the capture is real, but it
    # happens nine plies later and the queen gets to h1 by travelling
    # g1 -> c1 -> h1. Drawn alone, h1->a8 starts where nothing stands and the
    # journey is invisible. Same fault as the mate arrow that began on c7
    # after the rook had moved to c8: a legal engine move drawn from a square
    # the piece has not reached yet.
    route_idx: Dict[int, int] = {}
    launch_square = moves[payoff_idx][1].from_square
    for idx in range(payoff_idx - 1, -1, -1):
        ours, mv, _captured = moves[idx]
        if not ours or mv.to_square != launch_square:
            continue
        route_idx[idx] = 1
        launch_square = mv.from_square

    chosen = sorted(
        {0, payoff_idx} | set(flight_idx) | set(hunter_idx) | set(route_idx)
    )
    # Trim from the middle if we overflow, dropping the LAST hunter first.
    # The earliest hunter is the one that brings a new piece to bear -- Bd5
    # from a8 is what makes the rook run a second time -- while a later one is
    # usually that same piece shuffling (Bxe6 merely clears the blocker). The
    # first version trimmed from the front and threw away exactly the arrow
    # Mohit had just asked for.
    while len(chosen) > max_arrows:
        # Hunters go before route steps. Dropping a route step leaves the
        # payoff arrow starting from a square the piece never visibly reached,
        # which is the bug this whole block exists to avoid.
        for idx in reversed(chosen[1:-1]):
            if idx in hunter_idx and idx not in route_idx:
                chosen.remove(idx)
                break
        else:
            for idx in chosen[1:-1]:
                if idx not in route_idx:
                    chosen.remove(idx)
                    break
            else:
                chosen.remove(chosen[1])

    arrows: List[Dict[str, str]] = []
    for idx in chosen:
        ours, mv, _captured = moves[idx]
        if idx == payoff_idx:
            colour = "green"
        elif ours:
            colour = "blue"
        else:
            colour = "palegrey"
        arrows.append({
            "from": chess.square_name(mv.from_square),
            "to": chess.square_name(mv.to_square),
            "color": colour,
            "teach": True,
        })
    return arrows


def recommended_move_arrows(
    board_before: Optional[chess.Board],
    best_move_uci: Optional[str],
    pv_after_best: Optional[Sequence[str]] = None,
) -> List[Dict[str, str]]:
    """Draw the move the card tells them to play.

    Mohit 2026-10-06, on a card reading "O-O is a major blunder. Be5 was better
    -- it wins the rook" with a bare board: "now why not arrow here?".

    The best-move picture came only from _check_attack_arrows, which requires
    the move to give CHECK. Be5 does not, so a card naming a concrete prize
    drew nothing at all -- the same shape as the "you can win it with bxc5"
    card, on the other side of the board.

    The move arrow is always true: it is the instruction the sentence just
    gave. A target arrow is added only when the engine's own continuation
    leaves that piece where it is. On the reported card Be5 hits the rook on
    h8, the knight on d6 and the pawn on d4, and the stored line answers Rg8 --
    the rook walks. It IS won nine plies later, so the caption is fair, but
    drawing e5->h8 would say it is won on arrival, which is the claim v184
    stopped making.
    """
    if board_before is None or not best_move_uci:
        return []
    try:
        best = chess.Move.from_uci(str(best_move_uci))
        if best not in board_before.legal_moves:
            return []
        after = board_before.copy()
        after.push(best)
    except (ValueError, AssertionError):
        return []

    arrows: List[Dict[str, str]] = [{
        "from": chess.square_name(best.from_square),
        "to": chess.square_name(best.to_square),
        "color": "blue",
        "teach": True,
    }]

    # Which squares does their reply vacate? Anything on one of those is not
    # won here, whatever the caption promises later in the line.
    vacated = set()
    line = list(pv_after_best or ())
    if line:
        try:
            probe = after.copy()
            reply = probe.parse_san(str(line[0]))
            vacated.add(reply.from_square)
        except (ValueError, AssertionError):
            # An unreadable line is not permission to claim the target.
            return arrows

    mover = board_before.turn
    best_target = None
    for square in after.attacks(best.to_square):
        if square in vacated:
            continue
        piece = after.piece_at(square)
        if not piece or piece.color == mover or piece.piece_type == chess.KING:
            continue
        gain = 0
        try:
            gain = legal_exchange_gain(after, square, mover) or 0
        except (ValueError, TypeError):
            gain = 0
        if gain < 100:
            continue
        value = PIECE_VALUE_CP.get(piece.piece_type, 0)
        if best_target is None or value > best_target[1]:
            best_target = (square, value)
    if best_target is not None:
        arrows.append({
            "from": chess.square_name(best.to_square),
            "to": chess.square_name(best_target[0]),
            "color": "green",
            "teach": True,
        })
    return arrows


def back_rank_threat_arrows(
    board_before: Optional[chess.Board],
    played_move: Optional[chess.Move],
    pv_after_played: Optional[List[str]],
) -> List[Dict[str, str]]:
    """The back-rank mate the played move allows, drawn on the shown board.

    Mohit 2026-10-07, on a card reading "Bb3 lets Rxc3 win your rook on c3":
    "back rank misses too". Losing the rook is the smaller half of that move.
    On 6k1/p4ppp/6q1/8/1PbP4/P1r2P2/5KPP/2RQ4 b the rook on c3 is the only
    thing between White's rook and a back row where f7, g7 and h7 are all
    filled by Black's own pawns, so after Bb3 Rxc3 a quiet move loses to Rc8#.

    The caption says the king has no way out; this is the same statement in
    arrows. It is a THREAT, not a forced mate -- Black still holds with Be6 or
    Qf6 -- so the question the board is asked is the one a threat answers: if
    we spend a move elsewhere, does a heavy piece mate on our back rank? The
    null move asks exactly that, and the mate is proved on the board rather
    than inferred, so the arrow cannot outrun the position.

    Drawn in board_before coordinates, the frame the rendered board shares.
    """
    if board_before is None or played_move is None:
        return []
    try:
        probe = board_before.copy()
        probe.push(played_move)
    except (ValueError, AssertionError):
        return []
    us = board_before.turn
    boards = [probe]
    # Their best reply is usually what OPENS the file -- here the rook only
    # reaches c3 by capturing -- so the board after it is checked too.
    reply = (list(pv_after_played or []) or [None])[0]
    if reply:
        try:
            after_reply = probe.copy()
            after_reply.push(after_reply.parse_san(str(reply)))
            boards.append(after_reply)
        except (ValueError, AssertionError):
            pass
    back_rank = 0 if us == chess.WHITE else 7
    for board in boards:
        if board.turn == us:
            # A null move is illegal out of check, and "what if we do nothing"
            # is not the question to ask of a position where we must respond.
            if board.is_check():
                continue
            quiet = board.copy()
            quiet.push(chess.Move.null())
        else:
            quiet = board
        for move in quiet.legal_moves:
            if chess.square_rank(move.to_square) != back_rank:
                continue
            piece = quiet.piece_at(move.from_square)
            if piece is None or piece.piece_type not in (chess.ROOK, chess.QUEEN):
                continue
            landed = quiet.copy()
            landed.push(move)
            if not landed.is_checkmate():
                continue
            return [{
                "from": chess.square_name(move.from_square),
                "to": chess.square_name(move.to_square),
                "color": "red",
                "teach": True,
            }]
    return []


def mate_arrows_for_played_board(
    board_before: Optional[chess.Board],
    played_move: Optional[chess.Move],
    best_move_uci: Optional[str],
) -> List[Dict[str, str]]:
    """The same mate, drawn on the board the player is actually looking at.

    Mohit 2026-10-06: "now, no arrow at all, what's wrong with you". Removing
    the contradictory shape arrows and leaving the board blank was the wrong
    call -- he asked to SEE the mating pattern, not to see less. Silence beats
    contradiction, but a true picture beats both.

    The card renders the position AFTER the played move, so the mate picture
    built for the post-mate board cannot be reused: after Bd5 the rook has not
    gone to c8 and the bishop has left e6. What IS true of this board, and is
    exactly the lesson:

      c7 -> c8   the move that was mate
      e6 -> d7   the squares the bishop was covering from the square it just
      e6 -> f7   left, which is why the mate is gone

    e6 is already highlighted as the from-square, so the two yellow lines read
    as "your bishop was here, holding these". Every arrow is drawn in
    board_before coordinates, which is the frame both boards share.
    """
    if board_before is None or played_move is None or not best_move_uci:
        return []
    geometry = _mate_geometry_arrows(board_before, best_move_uci)
    if not geometry:
        return []
    try:
        mate_move = chess.Move.from_uci(str(best_move_uci))
    except (ValueError, AssertionError):
        return []
    # The mating move itself, not the piece-to-king line: on this board the
    # mating piece has not moved yet, so showing where it would GO is the
    # instruction.
    arrows: List[Dict[str, str]] = [{
        "from": chess.square_name(mate_move.from_square),
        "to": chess.square_name(mate_move.to_square),
        "color": "red",
        "teach": True,
    }]
    # Keep the cover lines, minus any that start from a square the played move
    # has since filled or emptied in a way that makes them unreadable.
    for arrow in geometry[1:]:
        if arrow["from"] == chess.square_name(mate_move.to_square):
            continue
        arrows.append(dict(arrow))
    return arrows[:4]


def shape_arrows_survive_mate_picture(
    mate_picture: Optional[List[Dict[str, str]]],
    best_move_arrows: Optional[List[Dict[str, str]]],
) -> bool:
    """False when the mate picture owns the card and the shape arrows must go.

    Mohit 2026-10-06, with the badge and caption both already fixed: "now shows
    missed mate, but arrows are still showing for missed skewer". The card read
    "Bd5 missed a checkmate" over an alignment picture (e8->d8, d8->c7, d5->a8)
    that a shape detector had drawn independently. Two surfaces agreeing and
    the loudest one still telling the old story.

    The mate geometry cannot just be moved onto the main board: it is true of
    the position AFTER the mating move, which is why it carries its own FEN. On
    the board the player sees, their bishop has already left e6, so e6->d7 is
    not a line that exists there. So the shape arrows go rather than get
    replaced -- silence beats contradiction -- and the mate picture stays on
    the surface whose board it is true of.
    """
    return not (bool(mate_picture) and bool(best_move_arrows))


def _mate_geometry_arrows(
    board_before: Optional[chess.Board],
    best_move_uci: Optional[str],
) -> List[Dict[str, str]]:
    """Show WHY the mate is mate: who covers the king's squares, and what of
    theirs is in the way.

    Mohit 2026-10-05, on the Rc8# card: "this is a proper mating pattern, if
    all squares of king are taken by our bishop and it's just behind it's own
    pawn so that's also taken, you know, this is a geometry to learn and
    remember".

    On `rn2kb1r/2R1p2p/p3B1p1/5p2/3pn3/7N/1PP2PPP/2B1K2R w` the king on e8 is
    mated by Rc8 because the bishop on e6 covers d7 and f7 while their own pawn
    on e7 and bishop on f8 take the rest. The card drew c7->c8 and said
    "forcing move at the exposed king", which names the move and teaches none
    of that. A player who sees the two bishop lines learns a pattern; a player
    who sees one rook arrow learns one move.

    Right-or-silent, and board-verified: nothing is drawn unless the move
    really is checkmate, and every cover arrow is a square the king would use,
    attacked by the named piece of ours.
    """
    if board_before is None or not best_move_uci:
        return []
    try:
        after = board_before.copy()
        mate_move = chess.Move.from_uci(str(best_move_uci))
        if mate_move not in after.legal_moves:
            return []
        after.push(mate_move)
    except (ValueError, AssertionError):
        return []
    if not after.is_checkmate():
        return []

    mated = after.turn                      # the side now to move is mated
    king_square = after.king(mated)
    if king_square is None:
        return []

    # The arrow starts where the mating piece ENDS UP. This picture renders on
    # the board after the mating move, where c7 is empty and the rook is on c8
    # -- the first version drew from c7 and so began on a bare square.
    arrows: List[Dict[str, str]] = [{
        "from": chess.square_name(mate_move.to_square),
        "to": chess.square_name(king_square),
        "color": "red",
        "teach": True,
    }]

    # Every square the king would run to, and the piece of ours covering it.
    # Squares blocked by their OWN men need no arrow -- the board already shows
    # the obstruction, and an arrow pointing at their own pawn would read as an
    # attack on it.
    for square in chess.SQUARES:
        if square == king_square:
            continue
        if chess.square_distance(square, king_square) != 1:
            continue
        occupant = after.piece_at(square)
        if occupant is not None and occupant.color == mated:
            continue                        # their own piece is in the way
        for coverer in after.attackers(not mated, square):
            if coverer == mate_move.to_square:
                continue                    # the mating piece is already drawn
            arrows.append({
                "from": chess.square_name(coverer),
                "to": chess.square_name(square),
                "color": "yellow",
                "teach": True,
            })
            break
        if len(arrows) >= 4:
            break
    return arrows


def _abandoned_defender_arrows(
    board_before: Optional[chess.Board],
    played_move: Optional[chess.Move],
    *,
    mover_is_user: bool,
    cp_loss: int,
    pv_after_played: Optional[Sequence[str]] = None,
) -> List[Dict[str, str]]:
    """Draw the piece the move stopped defending, and the hand that takes it.

    Mohit 2026-10-05, on the Qh5+ card: "i think arrows could be better, you
    know, may be one more step ahead... the problem was knight was already
    under attack and he got his queen too under attack with the pawn now, but
    arrows should also show attacked knight".

    On `rn1qkbnr/1bp1p1pp/p7/5p2/1p1PN3/1B3Q2/PPP2PPP/R1B1K1NR w` the knight on
    e4 is attacked TWICE -- the f5 pawn and the b7 bishop -- and defended once,
    by the queen on f3. Qh5+ is the defender walking away. The caption says so
    ("runs into fxe4, losing your knight on e4") but every arrow pointed at the
    queen, because _punishment_arrows draws pv_after_played[0] and the engine's
    immediate reply here is g6: a block that also hits the queen. The capture
    the sentence is about, fxe4, is three plies further on, and nothing looked
    that far.

    So this walks the stored line for the capture of a piece this move had been
    defending, and draws THAT. The claim still answers to the engine -- the
    capture has to appear in the line, we never infer it from the static board,
    which is the mistake that produced 34% bad arrows before v181.

    Measured over the corpus: 18,884 user moves (3.15%) move a defender of an
    already-attacked piece, 18,691 of them its ONLY defender, and in 3,272 the
    engine's line really does take it. 2,095 are attacked two or more times
    like this one, where the second attacker is drawn too so the picture says
    "two onto one" rather than merely "this is hanging".
    """
    if board_before is None or played_move is None:
        return []
    if not mover_is_user or (cp_loss or 0) < 100:
        return []
    if not pv_after_played:
        return []

    mover = board_before.turn
    enemy = not mover

    # Pieces we were defending that the opponent ALREADY attacked. The move
    # leaving is what changes the count, so a piece nobody was eyeing is not
    # this lesson.
    at_risk = set()
    for square in chess.SQUARES:
        piece = board_before.piece_at(square)
        if not piece or piece.color != mover or piece.piece_type == chess.KING:
            continue
        if square == played_move.from_square:
            continue
        if not board_before.attackers(enemy, square):
            continue
        if played_move.from_square not in board_before.attackers(mover, square):
            continue
        at_risk.add(square)
    if not at_risk:
        return []

    try:
        board = board_before.copy()
        board.push(played_move)
    except Exception:
        return []

    # When their very next move takes something ELSE, that is the punishment
    # and _punishment_arrows draws exactly it; reaching past it to a deeper
    # capture makes the picture less direct, not more. When the immediate
    # capture IS one of the pieces we stopped defending, we keep going -- the
    # primary arrow comes out the same and the second attacker gets drawn too.
    #
    # Measured over 400 games. Of 156 cards this fires on, 133 drew the same
    # primary arrow as the punishment picture and only added the second
    # attacker, which is worth keeping. Of the 14 that genuinely differed,
    # several were overriding an immediate capture (Bxg3, Rxb6, Bxg5) with one
    # three plies later; this gate drops those to 3. A blanket defer-on-capture
    # fixed the 14 but threw away all 133 enrichments, which is why the test
    # is on the SQUARE and not merely on is_capture.
    try:
        first = board.parse_san(str(list(pv_after_played)[0]))
        if board.is_capture(first) and first.to_square not in at_risk:
            return []
    except (ValueError, AssertionError, IndexError):
        return []

    for san in list(pv_after_played)[:6]:
        try:
            move = board.parse_san(str(san))
        except (ValueError, AssertionError):
            return []
        if move not in board.legal_moves:
            return []
        if (board.turn == enemy
                and move.to_square in at_risk
                and board.is_capture(move)):
            victim = chess.square_name(move.to_square)
            arrows: List[Dict[str, str]] = [{
                "from": chess.square_name(move.from_square),
                "to": victim,
                "color": "red",
                "teach": True,
            }]
            # The other attacker, when there is one. "Two of theirs onto one of
            # yours" is the countable fact the lesson rests on, and it is
            # invisible if only the capture is drawn.
            for other in board.attackers(enemy, move.to_square):
                if other == move.from_square:
                    continue
                arrows.append({
                    "from": chess.square_name(other),
                    "to": victim,
                    "color": "yellow",
                    "teach": True,
                })
                break
            return arrows
        board.push(move)
    return []


def _punishment_arrows(
    board_before: Optional[chess.Board],
    played_move: Optional[chess.Move],
    *,
    mover_is_user: bool,
    cp_loss: int,
    pv_after_played: Optional[Sequence[str]] = None,
) -> List[Dict[str, str]]:
    """Draw the engine's own refutation of a blunder, or nothing.

    Mohit 2026-09-17: "we want to make sure we understand the blunders and
    mistakes from each game and try to arrow them, so they make sense."

    Until v181 the victim was chosen by ``static_exchange_eval``, and that was
    the wrong authority twice over. Mohit 2026-09-28, on move 30 of
    26d74ad6 (`1k2n2r/p1p5/1p5p/8/3q4/1Q3B2/PP3PP1/4R1K1 w - - 0 30`), where
    the caption read "Qf7 lets Nd6 attack the queen on f7" and the board drew
    d4->f2: "wrong arrow here, look at stockfish what is this suggesting and
    what are you doing there?"

    Both failures are the same blind spot, SEE ignoring the king:

      * as a DEFENDER -- f2 is covered only by Kg1, so SEE scored the pawn
        +100 "free" when Qxf2+ Kxf2 simply drops the queen. The existing
        ``legally_hanging_pieces`` fallback below was written for the mirror
        case (king as the only ATTACKER) and never guarded this direction.
      * ``board.attackers()`` is PSEUDO-legal, so a pinned attacker produced
        arrows for captures that are not legal moves at all.

    So the guess is gone. ``pv_after_played`` is the engine's actual answer to
    the move the card has already called a mistake, and it is stored on 93% of
    them, which makes it both truer and better covered than anything SEE can
    infer from the static position.

    Measured 2026-09-28 over 400 real games / 2,561 user-mistake cards, with
    Stockfish depth 13 as an INDEPENDENT judge (an arrow is "bad" when the move
    it draws is 100cp or more worse than the best reply):

        builder                       cards drawn   bad     illegal
        SEE guess (to v180)               1529      34%       3
        engine refutation (this)          1475       2%       0

    Coverage is unchanged, so nothing is traded away for the correctness --
    the picture simply stops contradicting the sentence beside it. Of the two
    residual "bad" samples both draw the engine's OWN stored line and differ
    only because the judge ran shallower than the committed analysis.

    Two shapes, and silence otherwise:

      * the refutation is a capture -- one red arrow, the piece they take.
        Judged clean on 70 of 70 samples.
      * the refutation is quiet but creates a real threat -- red for their
        move, yellow for what it now attacks. Gated on a LEGAL capture
        existing after a null move, not on ``attacks()``, which is why all
        516 of these passed the exact legality check with none failing.

    A quiet reply that threatens nothing draws nothing: 30...Kg1 is not a
    punishment picture, and v180 drew several.
    """
    if board_before is None or played_move is None:
        return []
    if not mover_is_user or (cp_loss or 0) < 100:
        return []
    if not pv_after_played:
        return []
    try:
        after = board_before.copy()
        after.push(played_move)
        try:
            punish = after.parse_san(str(pv_after_played[0]))
        except (ValueError, AssertionError):
            return []
        if punish not in after.legal_moves:
            return []

        move_arrow = {
            "from": chess.square_name(punish.from_square),
            "to": chess.square_name(punish.to_square),
            "color": "red",
            "teach": True,
        }
        if after.is_capture(punish):
            return [move_arrow]

        post = after.copy()
        post.push(punish)
        if post.is_check():
            # A check is its own story and the check-arrow builder tells it.
            return []
        probe = post.copy()
        probe.push(chess.Move.null())  # hand them the move to test the threat

        best: Optional[tuple] = None
        for move in probe.legal_moves:
            if move.from_square != punish.to_square or not probe.is_capture(move):
                continue
            victim = probe.piece_at(move.to_square)
            if victim is None:
                continue
            value = PIECE_VALUE_CP.get(victim.piece_type, 0)
            # Pawn threats are noise on a blunder card; a piece is the lesson.
            if value >= 320 and (best is None or value > best[0]):
                best = (value, move.to_square)
        if best is None:
            return []
        return [
            move_arrow,
            {
                "from": chess.square_name(punish.to_square),
                "to": chess.square_name(best[1]),
                "color": "yellow",
                "teach": True,
            },
        ]
    except Exception:
        return []


# No hyphen or en dash in this set. These captions write square
# references as "the b7-pawn" and "the e-file", and a hyphen here made
# that look like the move b7. Leaving it out also stops O-O matching
# inside O-O-O, which is the behaviour wanted.
_SAN_TOKEN_STOPS = set(" \t\n.,;:!?()[]—’'\"")


def _names_the_move(text, san):
    """True when `san` appears in `text` as a standalone move token.

    A token check on a SAN this code generated, not a judgement about chess.
    Written as an explicit scan rather than a regex because SAN carries `+`,
    `#` and `=`, which word-boundary classes split in the wrong places, and
    because a word-boundary escape written through a shell heredoc has twice
    arrived in this file as a literal backspace that matched nothing.
    """
    if not text or not san:
        return False
    san = san.strip()
    start = 0
    while True:
        i = text.find(san, start)
        if i < 0:
            return False
        before_ok = i == 0 or text[i - 1] in _SAN_TOKEN_STOPS
        j = i + len(san)
        after_ok = j >= len(text) or text[j] in _SAN_TOKEN_STOPS
        if before_ok and after_ok:
            return True
        start = i + 1


def _lead_with_the_stalemate(caption, *, played_san, mover_is_user,
                             threw_away_win, best_move_san=None):
    """Put the draw in front of whatever the rules produced.

    The tail is kept only when it names the better move. Everything else on
    these cards is floor text, written because nothing better had fired -- the
    open file, the calm position, the tidy king -- and on the move that ended
    the game it reads as praise.

    The move is named once. All 68 user-side tails here already open with the
    played move ("Kg3 misses mate in 3", "You played Kg3; ..."), so naming it
    in the lead as well said it twice; the lead names it only when nothing
    after it will. docs/stalemate_scope.md
    """
    tail = (caption or "").strip()
    keep_tail = bool(tail) and _names_the_move(tail, best_move_san)
    tail_names_played = keep_tail and _names_the_move(tail, played_san)
    them = "your opponent" if mover_is_user else "you"
    subject = "Your opponent" if them == "you" else "You"

    if tail_names_played:
        left = f"{them.capitalize()} was left with no legal move"
    else:
        left = f"{played_san} leaves {them} with no legal move"

    if threw_away_win and mover_is_user:
        lead = f"You had this won. {left[0].upper()}{left[1:]}, so the game is a draw by stalemate."
        principle = ("When you are winning easily, check your opponent has a "
                     "move before you play.")
    elif threw_away_win:
        lead = (f"Your opponent was winning. {left[0].upper()}{left[1:]}, so "
                f"the game is a draw by stalemate.")
        principle = ("Keep playing when you are losing. Your opponent can "
                     "still go wrong.")
    else:
        lead = f"{left[0].upper()}{left[1:]}, so the game is a draw by stalemate."
        principle = ""

    if keep_tail:
        return f"{lead} {tail}"
    if principle:
        return f"{lead} {principle}"
    return lead


def lead_with_the_repetition(played_san, best_move_san=None):
    """A winning player's last move repeated the position and drew the game."""
    better = (f" {best_move_san} was better."
              if best_move_san and best_move_san != played_san else "")
    return (f"You had this won. {played_san} brings back the same position for the third "
            f"time, so the game is a draw. When you are winning, do not repeat your "
            f"moves.{better}")


_OPP_MISSED_SAN_FACTS = (
    "opp_missed_capture_san",
    "opp_missed_mate_san",
    "opp_missed_tactic_san",
)


# ── Which story is this card? ────────────────────────────────────────
#
# Mohit's rule, 2026-10-07: "when an arrow tells mistake or blunder any side
# (me or opponent) you should first find out if it's a bad move that opponent
# can punish or an opportunity lost... once you have that, build on it with my
# rule."
#
# One decision per card, made before any arrow is chosen, so every builder
# answers to the same verdict instead of each guessing on its own.
#
# cp_loss cannot tell these apart -- it is the same number in both. What tells
# them apart is WHERE the material moves, and Stockfish already stored both
# lines:
#
#   PUNISHMENT  the played line loses us material      -> draw what they do to us
#   OPPORTUNITY the played line is level, the best      -> draw the move we missed
#               line wins material
#   NEITHER     neither line moves material            -> claim nothing about material
#
# NEITHER is not a failure case, it is the honest one. Measured 2026-10-07 over
# 4,000 user mistakes: the material story is simply absent on most of them, and
# that is where the fabricated captions come from -- "you simply lose it for
# nothing" on a move that traded knight for knight.
#
# No engine call: both lines are already on the card. 0.79ms per move measured
# over 2,000 real cards.

_STORY_PIECE_VALUES = {
    chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3,
    chess.ROOK: 5, chess.QUEEN: 9,
}

# Two pawns, picked from the distribution and not by taste. Measured
# 2026-10-07 over 4,000 user mistakes against 4,946 engine-approved moves:
#
#   played_swing <= -1 : 34.0% of mistakes,  0.2% of good moves   168x
#   played_swing <= -2 : 21.3% of mistakes,  0.1% of good moves   210x
#   played_swing <= -3 : 15.6% of mistakes,  0.0% of good moves   770x
#   (best-played) >= +1: 36.5% of mistakes,  1.4% of good moves    25x
#   (best-played) >= +2: 19.8% of mistakes,  1.0% of good moves    20x
#
# One pawn already discriminates, but a 12-ply line that happens to stop in
# the middle of an exchange shows a spurious one-pawn swing -- truncation
# noise, not a punishment. Two pawns is out of that artifact's reach, and it
# puts the Nxd2 card (knight traded for knight, -1 over twelve plies) in
# `neither`, which is where reading the board by hand had already put it.
#
# For contrast, the positional detector measured the same day -- "traded a
# protected outpost for a passive piece" -- ran at 1.2x to 1.7x against its
# own base rate and was NOT built. A control run is the price of admission.
# The two axes take different floors, and the distribution is why.
#
# PUNISHMENT reads one absolute number off the end of a 12-ply line, so a line
# that stops mid-exchange shows a spurious one-pawn loss. Two pawns is out of
# that artifact's reach, and it puts Nxd2 (knight for knight, -1 over twelve
# plies) in `neither`, where reading the board by hand had already put it.
#
# OPPORTUNITY is a DIFFERENCE between two lines, where that artifact largely
# cancels, and a clean free pawn is worth exactly 1 -- the Nxe4 card. The
# measurement agrees: >= +1 gives 25x lift, better than >= +2's 20x. Raising
# it would throw away free pawns to buy nothing.
STORY_PUNISHMENT_FLOOR = 2
STORY_OPPORTUNITY_FLOOR = 1


def _story_material(board, side):
    ours = theirs = 0
    for piece in board.piece_map().values():
        v = _STORY_PIECE_VALUES.get(piece.piece_type, 0)
        if piece.color == side:
            ours += v
        else:
            theirs += v
    return ours - theirs


def _story_swing(board_before, first_san, line, side):
    """Net material for `side` across first_san + line. None if unplayable.

    `start` is measured BEFORE the first move, not after. Measuring it after
    silently drops the material that move itself takes, which classified a
    free pawn grab as "nothing happened" (the Nxe4 card) and an even knight
    trade as a 4-point loss (the Nxd2 card).
    """
    board = board_before.copy()
    start = _story_material(board, side)
    try:
        if first_san:
            board.push_san(str(first_san))
    except (ValueError, AssertionError):
        return None
    for san in line or ():
        try:
            board.push_san(str(san))
        except (ValueError, AssertionError):
            break
    return _story_material(board, side) - start


def _story_mate_in_line(board_before, first_san, line, side):
    """Who gets mated if this line is played out? 'mover', 'opponent', or None.

    Mohit 2026-10-08 on move 20 Nxf7 of 413fcce2: "don't understand arrow here
    at all." The card had eval_after -9980 and a stored line of Bxe3+ Qf2 Nf3#
    -- forced mate against him in three -- and the verdict said OPPORTUNITY,
    because the classifier counts pieces and no piece changes hands before the
    mate lands. Material is not the only thing a move can lose.
    """
    try:
        board = board_before.copy()
        if first_san:
            board.push_san(str(first_san))
    except (ValueError, AssertionError):
        return None
    if board.is_checkmate():
        return "mover" if board.turn != side else "opponent"
    for san in line or ():
        try:
            board.push_san(str(san))
        except (ValueError, AssertionError):
            return None
        if board.is_checkmate():
            # The side to move is the one with no escape.
            return "mover" if board.turn == side else "opponent"
    return None


def classify_move_story(fen_before, played_san, pv_after_played, pv_after_best,
                        best_move_san=None, mover_cp_loss=None):
    """Return (story, detail). story is 'punishment' | 'opportunity' | 'neither'.

    `detail` carries what the arrows need: for a punishment, the line the
    opponent plays; for an opportunity, the move that was missed.
    """
    try:
        board = chess.Board(str(fen_before))
        mover = board.turn
    except Exception:
        return "neither", {}

    # HORIZON. Mohit 2026-10-12: "for opportunity vs punishment for any
    # mistakes or blunders from both sides, max you should up for is 8 plies,
    # the payoff should be by the 4th move from any party."
    #
    # Punishment used to walk the WHOLE line, which measures where the engine
    # stopped rather than what the move did. Opportunity used 2 plies, which
    # is inside his horizon but does not see a payoff that needs a couple of
    # moves to arrive. One horizon now governs both verdicts and both sides.
    # 8 half-moves = 4 moves each side. Mohit 2026-10-13: "never go more
    # than 4 plies deep meaning 8 moves both sides" -- he counts a ply as a
    # move by BOTH sides, so four of his plies is eight half-moves. This
    # constant counts half-moves.
    #
    # Measured on 9,310 flagged cards before changing it from 16: the verdict
    # moves on 6 of them (0.1%). The horizon barely bites because most stored
    # lines are shorter than either bound -- 93% are 4 plies from before the
    # 2026-09-25 horizon fix, the newest are 12. The earlier note that "8
    # plies cost 17 cards their punishment verdict" was measured when the
    # punishment walk ran to the END of the line rather than to a horizon.
    STORY_HORIZON_PLIES = 8
    _pvp = list(pv_after_played or ())[:STORY_HORIZON_PLIES]
    _pvb = list(pv_after_best or ())[:STORY_HORIZON_PLIES]
    played_swing = _story_swing(board, played_san, _pvp, mover)
    best_swing = _story_swing(board, best_move_san, _pvb, mover)

    # The opportunity is judged at SHORT range: the missed move plus the one
    # reply to it. That is the least you need to see whether a capture gets
    # answered, and it is what separates a real chance from line drift.
    #
    # Measured on three cards read by hand first. Nxe4 -- a genuinely free
    # pawn -- shows +1 at every horizon including the move itself. Nxd2 and
    # Nc4 show 0 at short range and only reach +1 at ply 12, where the two
    # lines have wandered into different positions and the difference is an
    # artifact of where each one stopped. Comparing endpoints of two 12-ply
    # lines measures the lines, not the choice.
    # STAYS AT 2. Mohit's 8-ply rule is a CEILING ("max you should up for is
    # 8 plies"), and 2 is already inside it. I first read it as a target and
    # raised this to 8, which broke 15 tests in
    # test_move_story_decides_the_arrows.py -- including
    # test_an_opportunity_must_be_visible_at_short_range and
    # test_the_drift_really_is_late_and_the_chance_really_is_early, both built
    # from cards read by hand. An opportunity that only appears several plies
    # out is line drift, not a chance the player missed.
    _short = 2
    played_short = _story_swing(board, played_san,
                                list(pv_after_played or ())[:_short], mover)
    best_short = _story_swing(board, best_move_san,
                              list(pv_after_best or ())[:_short], mover)

    detail = {
        "played_material_swing": played_swing,
        "best_material_swing": best_swing,
        "played_material_swing_short": played_short,
        "best_material_swing_short": best_short,
    }

    # MATE IS ASKED BEFORE EITHER. The two axes below count material, and a
    # move can lose the game without a piece changing hands. Move 20 Nxf7 of
    # 413fcce2 walks into Bxe3+ Qf2 Nf3# and read as an OPPORTUNITY because
    # the material swing is 0 right up to the mate.
    _mated = _story_mate_in_line(board, played_san, pv_after_played, mover)
    if _mated == "mover":
        detail["punishment_line"] = list(pv_after_played or ())
        detail["ends_in_mate"] = True
        return "punishment", detail
    if (_story_mate_in_line(board, best_move_san, pv_after_best, mover)
            == "opponent" and _mated is None):
        detail["missed_move"] = best_move_san
        detail["missed_mate"] = True
        return "opportunity", detail

    # OPPORTUNITY IS ASKED FIRST, and the order is the whole point.
    #
    # Mohit 2026-10-08 on move 20 Qh4 of 043d6b9c, an opponent blunder:
    # "i don't think this is punishment, this is opportunity... read out
    # stockfish". He was right and the engine says so plainly: before Qh4
    # white is +4.80 with Nxh7 Kxh7 Qh3+ Kg8 Qxf5 winning a rook, and after
    # Qh4 it is -0.98. Nobody refutes Qh4. Black plays h6 and consolidates.
    #
    # Both axes fired on that card, and punishment used to win because it was
    # tested first. But its -4 does not exist until ply 8 -- slow drift long
    # after the moment -- while the missed win is on the board at ply 0. A
    # horizon cut cannot separate the two: the real punishment on move 17 Be6
    # is also only -1 by ply 6 and -3 by ply 8, the same shape. What differs
    # is that Qh4 has a large EARLY opportunity beside it and Be6 has none.
    #
    # So when a move both throws away a win and drifts into material later,
    # the win it threw away is the lesson, and the drift is its consequence.
    # Asking opportunity first says that, and it is measured at short range
    # already, so it only wins when the chance was really there and visible.
    # The best move must actually WIN something, not merely avoid a loss.
    # Testing the DIFFERENCE alone was wrong: it goes large whenever the
    # PLAYED move loses material, so asking opportunity first made it swallow
    # punishments -- 508 of 1,578 cards called an opportunity were also losing
    # 2+ immediately ("b5, short played -3, best +0"). A missed chance means
    # there was something there to take.
    # ...but the chance has to EXPLAIN the move, not merely exist beside it.
    #
    # Both axes above count MATERIAL. A move can be a disaster without a piece
    # changing hands for several plies, and then the material axis sees only
    # the small thing it can measure. Mohit 2026-10-17 on 4...Bd6, a 431cp
    # mistake the card answered with "they had Bxf5, grabbing your pawn on f5
    # for free": "taking a pawn should just be around 1 or 1.5 cp, right? not
    # 4 something, so obviously there is a bigger threat." And on the picture
    # that followed from the same verdict, a lone arrow at the pawn they did
    # not take: "i am not trying to save f5, the check is deadly, does the
    # arrow show it??"
    #
    # It did not, and it could not: this function decides the arrows as well
    # as the words, so a story chosen on material alone makes the board draw
    # the pawn too. The eval already knows better and was never asked.
    #
    # So when the engine's loss is far bigger than the chance that was missed,
    # the missed chance is a true fact and not the lesson. Fall through, and
    # the punishment branch below names what actually happens instead.
    #
    # Measured over 600 games / 423 cards where the material lead fires, by
    # the gap between what the move COST and what the chance WINS:
    #     gap < 100cp   231  54.6%   the capture is a fair summary
    #     gap >= 200cp  118  27.9%   <- refused here
    # with cases like "best Qxe3+ wins 100cp, move cost 773cp".
    _unexplained = None
    if mover_cp_loss is not None and best_short is not None:
        # best_short is in pawns; cp_loss in centipawns.
        _unexplained = abs(int(mover_cp_loss)) - (best_short * 100.0)
    if (best_short is not None and played_short is not None
            and best_short >= STORY_OPPORTUNITY_FLOOR
            and best_short - played_short >= STORY_OPPORTUNITY_FLOOR
            and played_short > -STORY_PUNISHMENT_FLOOR
            and (_unexplained is None or _unexplained < 200)):
        detail["missed_move"] = best_move_san
        return "opportunity", detail

    # Otherwise: they take something off us because of the move we played.
    if played_swing is not None and played_swing <= -STORY_PUNISHMENT_FLOOR:
        detail["punishment_line"] = _pvp
        return "punishment", detail

    return "neither", detail


def _text_names_reply(text: str, reply_san: Optional[str]) -> bool:
    """Token match on the reply, with or without its check mark.

    The pipeline's own test is a substring match (`"e6" in "Qe6"` is true),
    which is safe on sentences this file wrote and not on a model's prose.
    """
    if not text or not reply_san:
        return False
    norm = _normalize_san_for_match(reply_san)
    return any(_names_the_move(text, s) for s in
               {str(reply_san), norm, norm + "+", norm + "#"} if s)


def opponent_reply_picture(
    board_before: Optional[chess.Board],
    played_move: Optional[chess.Move],
    *,
    caption_text: str,
    caption_facts: Dict[str, Any],
    story: Optional[str],
    pv_after_played: Optional[Sequence[str]] = None,
    their_best_san: Optional[str] = None,
    strict_text: bool = False,
) -> Dict[str, Any]:
    """The teach arrows an OPPONENT card draws, chosen against its words.

    Lifted out of build_move_teaching_decision on 2026-11-13 so the choice can
    be made twice: once on the rule caption, and again in framework.decide
    after the stored model caption has replaced it. Mohit, the same day:
    "game review doesn't build arrows when opponent makes mistake". On
    3c8d0751 the rule caption for 29.Bxb7 was silent, so no arrow was chosen,
    and the stored caption that then took its place read "it lets Qg5+ come in
    with check" over an empty board.

    `strict_text` is for prose this file did not write: a token match on the
    reply, and no reply arrow when the reply and THEIR better move are the
    same three characters (7.Nf3 of the same game: "instead of e6" meant
    White's e5-e6, and the board drew Black's e7-e6).
    """
    inputs_pv = list(pv_after_played or ())
    _story = story
    _teach_arrows: List[Dict[str, str]] = []
    _after_opp_board = None
    try:
        _after_opp_board = board_before.copy()
        _after_opp_board.push(played_move)
    except Exception:
        _after_opp_board = None
    # ...but only when the caption is actually ABOUT our reply.
    #
    # An opponent card can recommend one of two different moves. The R12
    # opp-punish variants say "Play <our reply>". The fallback tiers say
    # "<their better move> was stronger" -- caption_fallback_tiers'
    # R_TIER_missed_principle, which names best_move_san. The arrow
    # builders only ever knew about the first, so on a fallback card the
    # words named THEIR move and the board drew OURS.
    #
    # Reported 2026-09-28 on eb189840 move 10: "Your opponent played d6;
    # Nxe4 was stronger - it wins a pawn", drawn with g5->f6 and f6->e7,
    # which is Bxf6. Two different moves on one card, which is the same
    # fault fixed on 2026-09-22 arriving by a different route.
    #
    # Their better move is NOT drawn instead: it is legal on the board
    # before their move, not on the board this card renders, so drawing
    # it would trade a mismatch for a picture of a position the player
    # cannot see. Silence beats contradiction.
    _reply_san = caption_facts.get("user_best_reply_san")
    _caption_text = str(caption_text or "")
    if strict_text:
        # Two engine sources can name our reply: the next position's best
        # move (the fact) and the first move of the line after their move.
        # They usually agree; when the soft caption quotes the line ("it lets
        # Qg5+ come in with check", 29.Bxb7 of 3c8d0751, where the fact says
        # g5) the move the words name is the one drawn -- if it is legal on
        # the board the card shows.
        _named = None
        for _cand in (_reply_san, (inputs_pv[0] if inputs_pv else None)):
            if not _cand or not _text_names_reply(_caption_text, _cand):
                continue
            if their_best_san and (_normalize_san_for_match(their_best_san)
                                   == _normalize_san_for_match(_cand)):
                continue   # the same characters name THEIR better move too
            _named = _cand
            break
        if _named:
            _reply_san = _named
        _caption_is_about_reply = _named is not None
    else:
        _caption_is_about_reply = bool(
            _reply_san and _normalize_san_for_match(_reply_san)
            in _normalize_san_for_match(_caption_text)
        )
    # The STORY chooses the branch. The text does not.
    #
    # This was `if the caption mentions our reply: draw our plan`, with the
    # story bolted onto the else arm -- so the old text test still outranked
    # it. On move 5 of 413fcce2 the caption says BOTH things: "they had
    # Nxe4, grabbing your pawn on e4 for free. Play d4 -- your pawn kicks
    # their bishop on c5." It saw "d4", took the first branch, and drew our
    # plan on a card whose lesson is the move THEY missed. Mohit, twice:
    # "there should have only been one arrow".
    #
    # An opportunity is about the move that was missed, full stop. Only
    # when there is no opportunity does the card fall back to what we
    # should do next, and only then does it matter whether the words name
    # it.
    if _story == "opportunity":
        _teach_arrows = _missed_move_arrow(
            board_before, _after_opp_board, caption_facts,
            caption_text,
        )
    elif _story == "punishment" and _caption_is_about_reply:
        # The whole plan, but only when there IS a plan -- material moves
        # our way and the card is about our reply.
        _teach_arrows = _line_sequence_arrows(
            _after_opp_board, inputs_pv
        ) or _line_sequence_arrows(
            _after_opp_board, caption_facts.get("user_reply_pv")
        ) or _reply_attack_arrows(
            board_before, played_move, _reply_san
        )
    elif _caption_is_about_reply:
        # `neither`: no material story, so no five-move plan. Mohit
        # 2026-10-08 on move 4 Nf6 of dfe1055c: "why so many arrows and
        # didn't understand the reason". The verdict was `neither` and the
        # card drew Nf3, Qh5, O-O, Bxc3, bxc3 -- with bxc3, an ordinary
        # recapture, painted green as the payoff -- while the words
        # mentioned Nf3 and nothing else. The recommended move is drawn,
        # because the caption names it, and nothing more is claimed.
        _teach_arrows = _reply_attack_arrows(
            board_before, played_move, _reply_san
        )
    else:
        _teach_arrows = []
    return {
        "arrows": list(_teach_arrows or []),
        "after_board": _after_opp_board,
        "reply_san": _reply_san,
        "about_reply": _caption_is_about_reply,
    }


def opponent_card_arrows(
    board_before, played_move, *, caption_text, caption_facts, story,
    pv_after_played=None, cp_loss=0, their_best_san=None, strict_text=False,
) -> List[Dict[str, str]]:
    """The whole text-dependent picture of an opponent card, in the
    pipeline's order: the reply picture, then (punishment only) what the
    blunder gives away, then the floor -- the reply the words name."""
    pic = opponent_reply_picture(
        board_before, played_move, caption_text=caption_text,
        caption_facts=caption_facts, story=story,
        pv_after_played=pv_after_played, their_best_san=their_best_san,
        strict_text=strict_text)
    arrows = pic["arrows"]
    if not arrows and story == "punishment":
        seen, arrows = set(), []
        pv = list(pv_after_played or ())
        for a in (list(_punishment_arrows(board_before, played_move,
                                          mover_is_user=False, cp_loss=cp_loss,
                                          pv_after_played=pv))
                  + list(_abandoned_defender_arrows(board_before, played_move,
                                                    mover_is_user=False,
                                                    cp_loss=cp_loss,
                                                    pv_after_played=pv))):
            k = (a["from"], a["to"])
            if k in seen:
                continue
            seen.add(k)
            arrows.append(a)
            if len(arrows) >= 4:
                break
    if not arrows and pic["about_reply"]:
        arrows = _named_move_arrow(pic["after_board"], pic["reply_san"])
    return arrows


def repick_opponent_arrows(
    arrows: Optional[List[Dict[str, str]]],
    *,
    chosen_for: Optional[str],
    final_text: Optional[str],
    fen_before: str,
    played_san: str,
    caption_facts: Dict[str, Any],
    pv_after_played: Optional[Sequence[str]] = None,
    cp_loss: int = 0,
    their_best_san: Optional[str] = None,
) -> List[Dict[str, str]]:
    """An opponent card's arrows, made to follow the words it ships with.

    Mohit 2026-11-13: "game review doesn't build arrows when opponent makes
    mistake". The pipeline picks an opponent card's picture from its own
    caption -- the reply it names, the move they missed -- and the review
    service then replaces that caption (the stored model sentence, the
    verify-softened sentence). On 3c8d0751, 6 of 13 opponent mistake/blunder
    cards had no arrow: the rule caption was silent, so nothing was picked,
    and the sentence that took its place named the reply ("it lets Qc5+ come
    in with check") over an empty board.

    Additive, measured on 8 of Mohit's reviews (2026-11-13): a first version
    that swapped the old picture for whatever the new words name exactly
    added arrows on 4 opponent cards and REMOVED them on 27, most of them true
    pictures the words describe without spelling the move ("lets you check
    while attacking their bishop on c5", drawn f3-d5, d5-c5). So:

      - a card with no arrows gets the reply the shipped words name;
      - a card with arrows keeps them, except when the words name THEIR
        better move and our reply is the same characters (7.Nf3 of 3c8d0751:
        "instead of e6" is White's e5-e6, the arrow was Black's e7-e6). Then
        the reply arrows go -- silence beats contradiction.
    Unchanged words, or no record of what the arrows were chosen for, return
    `arrows` as is.
    """
    arrows = list(arrows or [])
    if chosen_for is None or (final_text or "") == (chosen_for or ""):
        return arrows
    reply = caption_facts.get("user_best_reply_san")
    contradicted = bool(
        arrows and reply and their_best_san
        and _normalize_san_for_match(reply) == _normalize_san_for_match(their_best_san)
        and _text_names_reply(final_text or "", their_best_san))
    if arrows and not contradicted:
        return arrows
    try:
        board = chess.Board(fen_before)
        move = board.parse_san(played_san)
        story = caption_facts.get("move_story")
        common = dict(caption_facts=caption_facts, story=story,
                      pv_after_played=pv_after_played, cp_loss=cp_loss)
        if contradicted:
            old_pic = opponent_card_arrows(board, move, caption_text=chosen_for, **common)
            old_pairs = {(a.get("from"), a.get("to")) for a in old_pic}
            return [a for a in arrows if (a.get("from"), a.get("to")) not in old_pairs]
        new_pic = opponent_card_arrows(
            board, move, caption_text=final_text or "", strict_text=True,
            their_best_san=their_best_san, **common)
    except Exception as exc:                            # noqa: BLE001
        logger.warning("[opp_arrows] re-pick failed for %s: %r", played_san, exc)
        return arrows
    if os.environ.get("REVIEW_LEGACY_ARROWS", "false").strip().lower() != "true":
        new_pic = [a for a in new_pic if a.get("teach") is True]
    return list(new_pic)


def _caption_names_a_move_for(board: chess.Board, text: str) -> bool:
    """True when a token in `text` is a legal move for the side to move."""
    for raw in str(text or "").split():
        tok = raw.strip(".,;:!?()[]\"'—’")
        if not tok or not (tok[0] in "KQRBNOa" or tok[0] in "bcdefgh"):
            continue
        if not any(ch.isdigit() for ch in tok) and not tok.startswith("O-O"):
            continue
        try:
            board.parse_san(tok)
            return True
        except (ValueError, AssertionError):
            continue
    return False


def opponent_answer_named(
    *,
    fen_before: str,
    played_san: str,
    caption_facts: Dict[str, Any],
    pv_after_played: Optional[Sequence[str]] = None,
    caption_text: str = "",
) -> Tuple[Optional[str], List[Dict[str, str]]]:
    """One sentence naming our best answer to their mistake, and its picture.

    Mohit 2026-11-13, asked whether an opponent mistake card whose words name
    no move of ours should get a sentence naming the answer or an arrow drawn
    anyway: "best of both". So both, from ONE source: _reply_attack_arrows,
    which draws the answer only when the board proves it does something -- a
    check, a capture that wins material, or an attack on a piece that can be
    won (king-aware exchange count). The sentence is written from those same
    arrows, so the words and the picture cannot disagree. A quiet answer gets
    nothing: "play Kg2" with no reason is a move list, not a lesson.

    The answer is the next position's engine move (the fact), else the first
    move of the line after their move; it must be legal on the board shown.
    """
    try:
        board = chess.Board(fen_before)
        played = board.parse_san(played_san)
        after = board.copy()
        after.push(played)
    except Exception:
        return None, []
    # A card whose words already recommend a move of ours keeps that one
    # recommendation; a second would compete with it.
    if _caption_names_a_move_for(after, caption_text):
        return None, []
    candidates = [caption_facts.get("user_best_reply_san")]
    if pv_after_played:
        candidates.append(pv_after_played[0])
    for san in candidates:
        if not san:
            continue
        try:
            reply = after.parse_san(str(san))
        except (ValueError, AssertionError):
            continue
        arrows = _reply_attack_arrows(board, played, str(san))
        if not arrows:
            continue                 # quiet: try the line's first move, else say nothing
        reply_san = after.san(reply)
        checks = any(a.get("color") == "red" for a in arrows)
        targets = [a["to"] for a in arrows if a.get("color") == "green"]
        captured = after.piece_at(reply.to_square)
        parts: List[str] = []
        if checks:
            parts.append("it checks the king")
        if captured is not None:
            # A capture is said first: 965ffb54 12.Nxd5 read "Bxd5: it attacks
            # their pawn on a2" for a move that takes back their knight.
            parts.append(f"it takes their {chess.piece_name(captured.piece_type)} "
                         f"on {chess.square_name(reply.to_square)}")
        for sq in targets[:1]:
            piece = after.copy()
            piece.push(reply)
            p = piece.piece_at(chess.parse_square(sq))
            if p is not None:
                parts.append(f"attacks their {chess.piece_name(p.piece_type)} on {sq}")
        if not parts:
            return None, []
        if len(parts) > 1:
            parts[-1] = parts[-1].replace("it ", "", 1)
            why = ", ".join(parts[:-1]) + " and " + parts[-1]
        else:
            why = parts[0] if parts[0].startswith("it ") else "it " + parts[0]
        return f"Your best answer is {reply_san}: {why}.", arrows
    return None, []


def _named_move_arrow(
    board: Optional[chess.Board], move_san: Optional[str]
) -> List[Dict[str, str]]:
    """The last-resort picture: the move the card just told them to play.

    Mohit 2026-10-18, asked whether the recommended move should draw its own
    blue arrow when nothing else is drawable: "yes, it should always draw it's
    own blue arrow".

    One arrow, blue, and no second claim. It is the weakest picture in the file
    and the only one that cannot be wrong: every other builder asserts
    something about the position -- this piece is winnable, that king is
    mated, this line is forced -- and each of those assertions is a chance to
    be false. This one restates the sentence. The move is parsed on the board
    the card renders, so an arrow is drawn only once the move is confirmed
    legal there, and `None` and unreadable SAN both come back empty rather
    than guessing.

    It is deliberately NOT folded into _reply_attack_arrows. Two fallbacks in
    the selector are gated on `not _teach_arrows`, so a builder that always
    returned something would shadow the five-move plan and the punishment
    picture with a single arrow. This is called last instead, once every
    richer builder has declined.
    """
    if board is None or not move_san:
        return []
    try:
        move = board.parse_san(str(move_san))
    except (ValueError, AssertionError, TypeError):
        return []
    if move is None or move not in board.legal_moves:
        return []
    return [{
        "from": chess.square_name(move.from_square),
        "to": chess.square_name(move.to_square),
        "color": "blue",
        "teach": True,
    }]


def _missed_move_arrow(board_before, board_after, facts, caption):
    """One arrow for the move they missed, when the board still shows it.

    Mohit 2026-10-07, on move 5 of 413fcce2 -- "Opponent's O-O is a mistake --
    they had Nxe4, grabbing your pawn on e4 for free": "you already saw a
    knight could take the pawn and then there is no action, so there is no
    recapture, so obviously it was winning, in that case there should have
    only been one arrow, correct?"

    He is right. Nothing recaptures on e4, so the idea is complete in one move
    and there is no line to walk. The card drew five arrows of the engine's
    plan for the OTHER side, and once those were dropped it drew none.

    The move is taken from the FACT the sentence was built from, never from
    the sentence. The first attempt asked whether the caption contained the
    SAN, and over 3,311 opponent cards that admitted plain wrong pictures: a
    card reading "Bishop out before Nf3 keeps the f4 option open" drew g1->f3,
    and one reading "Play O-O -- it tucks your king away" -- an instruction to
    US -- drew THEIR king castling. A string match cannot license a claim
    about the board. `opp_missed_capture_san` and its two siblings are what
    `R12_blunder.opp_failure_missed_capture` renders from, so an arrow built
    from them is drawing the move the sentence is actually about.

    The board is still asked as well. The standing rule was never to draw
    their better move, because it is legal before their move and not on the
    board the card renders, and "a picture of a position the player cannot
    see" is the fault this file has spent months removing. That rule is right
    whenever the played move disturbed the squares involved and too blunt when
    it did not: castling moved e8->g8 and h8->f8, the knight is still on f6
    and the pawn still on e4, so f6->e4 reads exactly as it should. A null
    move hands the turn back -- the same technique the threat test uses -- and
    the move must still be legal after it. That fails precisely when the piece
    has moved, the target is gone, or the path is now blocked.
    """
    if board_before is None or board_after is None or not isinstance(facts, dict):
        return []
    # The move comes from the VERDICT, which holds Stockfish's own best move.
    #
    # It used to come from the detector facts below, and they are gated far
    # more narrowly than the verdict: measured over 486 opponent cards the
    # classifier calls an opportunity, the detector fact was absent on 287
    # (59%) and the card drew nothing -- while 286 of those 287 missed moves
    # are plain captures. Rxa8, Bxc5, Rxf5, Bxg5. The engine knew, the verdict
    # agreed, and the arrow asked a third party that said nothing.
    #
    # The detector facts stay as a fallback, because they also carry missed
    # MATES and tactics that the material classifier records differently.
    best_san = None
    story_detail = facts.get("move_story_detail")
    if facts.get("move_story") == "opportunity" and isinstance(story_detail, dict):
        best_san = story_detail.get("missed_move") or None
    if not best_san:
        for key in _OPP_MISSED_SAN_FACTS:
            value = facts.get(key)
            if value:
                best_san = str(value)
                break
    if not best_san:
        return []
    best_san = str(best_san)
    # The fact licenses the chess claim; this only asks that the words on the
    # card explain the picture beside them. 42 of 230 cards carrying the fact
    # rendered a variant that never mentions the move, and an arrow nobody
    # explained is the complaint that started all of this.
    if not _names_the_move(str(caption or ""), best_san):
        return []
    try:
        move = board_before.parse_san(best_san)
    except (ValueError, AssertionError):
        return []
    probe = board_after.copy()
    try:
        probe.push(chess.Move.null())
    except (ValueError, AssertionError):
        return []
    if move not in probe.legal_moves:
        return []
    return [{
        "from": chess.square_name(move.from_square),
        "to": chess.square_name(move.to_square),
        "color": "blue",
        "teach": True,
    }]


try:  # used by describe_line_steps to tell a sacrifice from a capture
    from services.caption_facts import legal_exchange_gain
except Exception:  # pragma: no cover - keeps import order faults non-fatal
    legal_exchange_gain = None

_STEP_PIECE_WORD = {
    chess.PAWN: "Pawn", chess.KNIGHT: "Knight", chess.BISHOP: "Bishop",
    chess.ROOK: "Rook", chess.QUEEN: "Queen", chess.KING: "King",
}


def cheaper_chasers(fen_before, played_san, limit=2):
    """Moves the opponent has that hit the piece we just moved, with something
    worth less than it.

    Mohit 2026-10-08, on "Their queen has to come straight back to d8": "but
    why can't the queen stay there, why it has to come back to d8?"

    Fair, because "has to" overstated it and the card never said why. Checked
    on the board: after 1.e4 e6 2.d4 Qh4 the queen is attacked by NOTHING. It
    is not forced anywhere. What is true is that White can hit it with Nf3 or
    g3 whenever he likes -- moves he wants to play regardless -- and every
    square the queen could go to forward is covered, so its only safe squares
    are the ones it came from.

    A chaser worth LESS than the piece it hits is what wins the tempo: a pawn
    or a knight attacking a queen must be answered, a queen attacking a queen
    is just a trade offer. So the value test is the rule, not a list of piece
    types.

    Returns a list of SANs, most valuable chase first, or [].
    """
    try:
        board = chess.Board(str(fen_before))
        move = board.parse_san(str(played_san))
    except Exception:
        return []
    piece = board.piece_at(move.from_square)
    if piece is None:
        return []
    worth = _STORY_PIECE_VALUES.get(piece.piece_type, 0)
    if worth < 3:
        return []            # nobody gains a tempo by chasing a pawn
    board.push(move)
    landed = move.to_square
    if board.attackers(not piece.color, landed):
        return []            # already attacked: that is a different card
    found = []
    for candidate in board.legal_moves:
        attacker = board.piece_at(candidate.from_square)
        if attacker is None:
            continue
        if _STORY_PIECE_VALUES.get(attacker.piece_type, 0) >= worth:
            continue         # same value or more: a trade offer, not a chase
        after = board.copy()
        after.push(candidate)
        if landed not in after.attacks(candidate.to_square):
            continue
        # The chaser must not simply hang where it lands.
        if after.attackers(piece.color, candidate.to_square) and not \
                after.attackers(not piece.color, candidate.to_square):
            continue
        found.append((_STORY_PIECE_VALUES.get(attacker.piece_type, 0),
                      board.san(candidate)))
    found.sort()
    return [san for _value, san in found[:limit]]


def move_is_undone(fen_before, played_san, pv_after_played, within=6):
    """Does the piece that moved have to come straight back?

    Mohit 2026-10-08 on move 2 Qh4 of a French: "why is this a mistake?" No
    material changes hands -- the classifier says `neither` -- and the card
    said "brings the queen to a more active spot", which is praise for the
    thing that is wrong. The engine's own answer is Nc3 Qd8: the queen goes
    out and walks straight home while White develops. That is the reason, and
    it is on the board rather than in anyone's judgement.

    The piece is FOLLOWED, not the square. python-chess does not track
    identity, so the first version matched any friendly piece landing on the
    origin and reported "the pawn goes back to b7" (a bishop landed there) and
    "the knight goes back to g1" (that was castling). Half of every hit was
    noise: 10.5% of mistakes before the fix, 5.2% after.

    Measured over 4,000 user mistakes against 4,946 engine-approved moves:
    5.2% against 0.3%, a lift of 17x. For comparison, the positional detector
    rejected on 2026-10-07 ran at 1.2x.

    Returns {piece, home, plies, san} or None.
    """
    try:
        board = chess.Board(str(fen_before))
        move = board.parse_san(str(played_san))
    except Exception:
        return None
    piece = board.piece_at(move.from_square)
    if piece is None:
        return None
    if board.is_capture(move):
        return None                        # it took something: the trip paid for itself
    home = move.from_square
    standing_on = move.to_square
    board.push(move)
    for index, san in enumerate(list(pv_after_played or ())[:within], start=1):
        try:
            step = board.parse_san(str(san))
        except (ValueError, AssertionError):
            return None
        if step.to_square == standing_on:
            return None                    # it was captured; it never went home
        if step.from_square == standing_on:
            if board.is_capture(step):
                return None                # it took something on the way
            if step.to_square == home:
                return {
                    "piece": chess.piece_name(piece.piece_type),
                    "home": chess.square_name(home),
                    "plies": index,
                    "san": str(san),
                }
            standing_on = step.to_square
        board.push(step)
    return None


def _say_the_move_is_undone(undone, mover_is_user, chasers=None):
    """One plain sentence for a move that undoes itself, and why.

    Mohit 2026-10-08: "but why can't the queen stay there, why it has to come
    back to d8?" The first version said "has to come straight back" and left
    that unanswered -- and "has to" was not even accurate, because on the
    French card nothing attacks the queen at all. What is true is that a
    cheaper piece can chase it for free, so naming the chaser answers the
    question with a move he can look at.
    """
    if not undone:
        return ""
    whose = "Your" if mover_is_user else "Their"
    piece = undone["piece"]
    home = undone["home"]
    if chasers:
        chase = " or ".join(chasers)
        return (f"{chase} chases the {piece} away, so it goes back to {home}. "
                f"The move loses time.")
    # Not "comes straight back to e6" about a bishop that has just left e6: the
    # card is read beside the move it played, and nobody has gone back yet.
    return (f"{whose} {piece} was better on {home}. "
            f"The move loses time.")


def _say_the_plan_is_blocked(blocked, mover_is_user):
    """One plain sentence for a move that stands in its own side's way.

    Mohit 2026-10-21, on move 6 Nc3 of his own game, which the card described
    as "Their knight comes straight back to b1. The move loses time.":

        "I think the NC3 blocks your own c pawn gives a better study, of chess
         you know, the other caption is more to just to dhwatever wihtout any
         learning, that's more of cramming part... we are teaching them the
         concepts"

    He is right twice over. The knight is never attacked on c3 -- the engine
    walks it back to b1 to regroup via d2 -- so "loses time" reads the
    manoeuvre backwards. And the reason the move is an inaccuracy is sitting
    one square away: the knight stands in front of its own c-pawn, c4 is legal
    before it and illegal after, and the engine's own line plays c4 next.

    Which is the whole point of the tier order. The reasoner returns all three
    answers on that card -- blocked_a_plan (CAUSE), engine_undoes_it
    (EVIDENCE), returns_home (SYMPTOM) -- and the shipped caption spoke the
    symptom because nothing told it that causes outrank consequences.

    Returns "" unless OUR move is the thing in the way. A move of the better
    line that became illegal for some unrelated reason is a coincidence, not
    a lesson, and this sentence would be a confident wrong claim about it.
    """
    if not blocked or not blocked.get("in_the_way"):
        return ""
    whose = "Your" if mover_is_user else "Their"
    their = "your" if mover_is_user else "their"
    played_piece = blocked.get("played_piece") or "piece"
    where = blocked.get("played_to") or ""
    san = blocked.get("san") or ""
    if not where or not san:
        return ""
    if not blocked.get("is_pawn_push"):
        # The "took the square your own piece wanted" branch is real -- a queen
        # landing on d7 where the knight belonged is a lesson -- but reading
        # the corpus it produced lines like "Your bishop on b2 takes the square
        # your own bishop wanted for Bb2", and the claim is weaker anyway
        # because the piece usually has another square. It stays quiet until it
        # has been read through on its own terms.
        return ""
    return (f"{whose} {played_piece} on {where} blocks {their} own "
            f"{blocked.get('file')}-pawn. The better line plays {san}.")


# 6 -> 8 to match the arrow budget. The card joins steps to arrows by
# from/to and prints only the ones that pair, so a step list shorter than
# the arrows leaves the payoff arrow -- the dark-red one, the whole point
# -- drawn with nothing said about it. On Mohit's Bd3 card that was the
# last gap: seven arrows through to Nxh1, six steps, and the sentence
# naming the fork landed inside the overlap only by luck.
_SWAP_VALUE = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5,
               chess.QUEEN: 9, chess.KING: 0}


def _piece_given_up(board, move, next_san=None):
    """Is the piece making this capture really given up?

    The exchange count on the square says the CAPTURE loses material, but not
    WHICH piece pays for it. On move 23 of 0c5081ef (24.Qxe5 Qxe5 25.Rxe5
    Rxe5) the count on e5 ends two points down because a rook is lost at the
    end, and the card said "Queen gives itself up on e5" about a queen that is
    swapped for the other queen.

    The piece is given up only when what it took, plus what its side can take
    back straight after the reply, is worth less than the piece itself. The
    reply is the line's next move when that takes on the square, else the
    cheapest legal one. A king that takes back cannot itself be taken.
    """
    square = move.to_square
    mover = board.turn
    piece = board.piece_at(move.from_square)
    victim = board.piece_at(square)
    if piece is None:
        return False
    took = _SWAP_VALUE.get(victim.piece_type, 0) if victim else 1  # en passant
    after = board.copy(stack=False)
    after.push(move)
    replies = [m for m in after.legal_moves if m.to_square == square and after.is_capture(m)]
    if not replies:
        return False
    reply = None
    if next_san:
        try:
            parsed = after.parse_san(str(next_san))
            if parsed in replies:
                reply = parsed
        except (ValueError, AssertionError):
            reply = None
    if reply is None:
        reply = min(replies, key=lambda m: _SWAP_VALUE.get(after.piece_type_at(m.from_square), 0))
    taker = after.piece_type_at(reply.from_square)
    after.push(reply)
    back = 0
    if taker != chess.KING and any(
            m.to_square == square and after.is_capture(m) for m in after.legal_moves):
        back = _SWAP_VALUE.get(taker, 0)
    return took + back < _SWAP_VALUE.get(piece.piece_type, 0)


def describe_line_steps(fen_before, first_san, line, max_steps=8, mover_is_user=None):
    """Turn an engine line into one short sentence per move.

    Mohit 2026-10-08, looking at a five-arrow board: "can we write short
    sentences there, like bishop sacrifices on h7 and then checks king, king
    takes back, fork, something very easy to explain, very short sentences."

    Arrows show WHERE. They cannot show what kind of thing is happening, and a
    player who does not already see the tactic cannot read it off three lines.
    So each ply gets a sentence of a few words, in the order they happen.

    Every sentence is derived from the board after that move -- the piece that
    moved, what it took, whether the king is in check, whether it now attacks
    two pieces worth taking. Nothing is inferred from the caption or from the
    evaluation.

    Each step also carries `captured_square`: where a piece just died. The card
    paints that square red, because Mohit's other half of the same note was
    "the piece that is under attack should have a red background or something,
    so we see that this is gone".

    Castling is said as castling, not as a king move ("King goes to g1"):
    "You castle." / "They castle." when mover_is_user says whose card this is
    (the first move's side), else "White castles." / "Black castles.".

    Returns a list of dicts: san, text, from, to, captured_square, side.
    """
    try:
        board = chess.Board(str(fen_before))
    except Exception:
        return []
    moves = [first_san] + list(line or ())
    mover = board.turn
    steps = []
    previous_to = None
    for _step_index, san in enumerate(moves[:max_steps]):
        if not san:
            break
        try:
            move = board.parse_san(str(san))
        except (ValueError, AssertionError):
            break
        piece = board.piece_at(move.from_square)
        if piece is None:
            break
        word = _STEP_PIECE_WORD.get(piece.piece_type, "Piece")
        square = chess.square_name(move.to_square)
        is_capture = board.is_capture(move)
        victim = board.piece_at(move.to_square)
        captured_square = square if is_capture else None

        # Does this capture lose material where it lands? Then it is a
        # sacrifice, and saying "takes the pawn" hides the whole point.
        sacrifice = False
        if is_capture:
            try:
                gain = legal_exchange_gain(board, move.to_square, board.turn,
                                           first_move=move)
                sacrifice = gain is not None and gain < 0
                # A losing count is not the same as THIS piece being given
                # up: a queen swapped for a queen is a trade, even when a
                # rook is lost later on the same square.
                if sacrifice:
                    _next = (moves[_step_index + 1]
                             if _step_index + 1 < len(moves) else None)
                    sacrifice = _piece_given_up(board, move, _next)
            except Exception:
                sacrifice = False

        after = board.copy()
        after.push(move)

        if board.is_castling(move) and not after.is_checkmate():
            if mover_is_user is None:
                text = f"{'White' if piece.color == chess.WHITE else 'Black'} castles."
            else:
                text = ("You castle." if (piece.color == mover) == bool(mover_is_user)
                        else "They castle.")
        elif after.is_checkmate():
            text = f"{word} mates on {square}."
        elif sacrifice:
            text = f"{word} gives itself up on {square}."
        elif is_capture and previous_to == move.to_square:
            text = f"{word} takes back on {square}."
        elif is_capture and victim is not None:
            text = f"{word} takes the {chess.piece_name(victim.piece_type)} on {square}."
            # The reason, when the board proves one (tester R141: "Bishop
            # takes the rook on f7." said what, never why).
            if (victim.piece_type != chess.PAWN and not after.is_check()
                    and not any(m.to_square == move.to_square for m in after.legal_moves)):
                text = text[:-1] + ", and nothing can take it back."
        elif is_capture:
            text = f"{word} takes on {square}."
        elif after.is_check():
            text = f"{word} checks the king from {square}."
        else:
            text = f"{word} goes to {square}."

        if after.is_check() and not after.is_checkmate() and "check" not in text:
            text += " Check."

        # Two pieces hit at once is the thing a player most often cannot see,
        # so it is named.
        #
        # The double attack comes from caption_facts.forked_pair, because the
        # why-builder asks the same question of the same line and the two
        # answers must not be able to disagree. Each piece is named with its
        # square ("the knight on c3 and the knight on e4", never "the knight
        # and the knight"), and the word "fork" is said only when the fork
        # prover shows that whatever they reply, one of the two is taken
        # (position_reasons.is_proved_fork); otherwise the step says what the
        # board shows: it attacks both. (2026-12-13.)
        # A check that also hits two pieces names the king with them, so the
        # step and the card read the same pieces once (everything_it_hits).
        _pair = forked_pair(after, move.to_square)
        fork_targets = []
        if _pair is not None:
            try:
                from services.position_reasons import is_proved_fork
                _proved = is_proved_fork(board, move)
            except Exception:                    # noqa: BLE001
                _proved = False
            from services.caption_facts import everything_it_hits
            _all = everything_it_hits(after, move.to_square) or [_pair[0], _pair[1]]
            _named = [f"the {n} on {sq}" for n, sq in _all]
            if len(_named) == 2:
                _list = f"{_named[0]} and {_named[1]}"
                text += (f" It forks {_list}." if _proved else f" It attacks both {_list}.")
            else:
                _list = ", ".join(_named[:-1]) + f" and {_named[-1]}"
                text += (f" It forks {_list}." if _proved else f" It attacks {_list}.")
            # The squares the arrows are drawn to, from the board this ply
            # happens on. The card replays the line and draws them on that
            # frame, so a fork is never drawn on a position it is not true of.
            fork_targets = [sq for _, sq in _all]

        steps.append({
            "san": str(san),
            "text": text,
            "from": chess.square_name(move.from_square),
            "to": square,
            "captured_square": captured_square,
            "fork_targets": fork_targets,
            "side": "mover" if piece.color == mover else "opponent",
        })
        previous_to = move.to_square
        board.push(move)
    return steps


def _say_the_missed_chance(board_before, best_san, mover_is_user, caption):
    """Name the chance that was there, and what it takes. Or say nothing.

    Mohit 2026-10-07, after the arrows started obeying the verdict: the words
    still did not. A card whose verdict is `opportunity` knows the move the
    engine wanted, and 171 of 1,322 such cards never mentioned it -- they said
    "Bb7.", or "you still have 4 pieces waiting at home", while the engine had
    a move worth up to eight pawns. The arrow was then suppressed too, because
    an arrow nobody explains is the fault this file exists to prevent, so the
    lesson reached the player in neither form.

    This speaks ONLY where the board can say why:

        the move is mate          -> say it is mate
        the move captures         -> name the piece and square it takes
        quiet, or a check whose   -> say NOTHING. "Qf6 was better" with no
        point lands later            reason is the thing we are trying to
                                     stop; silence is better than a bare SAN.

    That covers 129 of the 171 (75%). The other 42 keep their caption as it is
    and still draw no arrow, which is honest: we cannot explain the move, so we
    do not point at it.

    Returns the sentence, or "" .
    """
    if board_before is None or not best_san:
        return ""
    if _names_the_move(str(caption or ""), best_san):
        return ""          # the card already says it
    try:
        move = board_before.parse_san(str(best_san))
    except (ValueError, AssertionError):
        return ""
    if move not in board_before.legal_moves:
        return ""

    after = board_before.copy()
    after.push(move)
    subject = "You had" if mover_is_user else "Your opponent had"

    if after.is_checkmate():
        return f"{subject} {best_san}, which is checkmate."

    if not board_before.is_capture(move):
        return ""          # nothing the board can point at

    # A SACRIFICE must not be sold as a capture. Nxh7 on move 20 of 043d6b9c
    # takes a pawn and loses a knight to Kxh7; its point is the deflection
    # that wins the rook two plies later. "taking your pawn on h7" is true
    # about the first move and false about the idea, which is the exact
    # failure this whole thread has been about. If the capture does not stand
    # up on its own square, the board cannot say why the move was good here,
    # so nothing is said.
    try:
        from services.caption_facts import legal_exchange_gain
        _gain = legal_exchange_gain(
            board_before, move.to_square, board_before.turn, first_move=move
        )
    except Exception:
        _gain = None
    if _gain is not None and _gain < 0:
        return ""

    victim = board_before.piece_at(move.to_square)
    if victim is None:     # en passant: the pawn is not on the landing square
        return f"{subject} {best_san}, taking a pawn."
    piece_name = chess.piece_name(victim.piece_type)
    square = chess.square_name(move.to_square)
    owner = "their" if mover_is_user else "your"
    # Nothing defends it -- the strongest, simplest version of the fact.
    if not after.attackers(after.turn, move.to_square):
        return (f"{subject} {best_san}, taking {owner} {piece_name} on "
                f"{square} for free.")
    return f"{subject} {best_san}, taking {owner} {piece_name} on {square}."



def _drop_the_better_move_clause(caption: str, best_san: str) -> str:
    """Remove the "X was stronger" half, keep what the move actually did.

    In a position already lost by six pawns the engine's preference between
    two losing moves is not stable enough to instruct from -- it inverted
    between depth 22 and 28 on the card that prompted this. What the played
    move DID is still true and still worth saying; what it should have been
    is not.
    """
    import re as _re
    if not caption or not best_san:
        return caption
    # TRUNCATE at the instruction, do not filter around it. Whatever follows
    # "Kc5 was better" is commentary on Kc5: dropping only the middle sentence
    # left "Kxe5 is a mistake. The same piece on a square that attacks more
    # targets is the stronger move." -- a principle with nothing left to point
    # at. feedback_principle_bank_is_filler
    sentences = _re.split(r"(?<=[.!?])\s+", caption.strip())
    kept = []
    for sentence in sentences:
        if best_san in sentence:
            break
        kept.append(sentence)
    # A closing habit sentence survives the cut. smartchesscoach-24, on the
    # counter-attack lesson landed in 72204b9a, which names the better move in
    # sentence ONE: breaking there threw away "When something of yours is
    # attacked, look for your own attack before you move it", which does not
    # depend on the engine's preference and stays true in a decided position.
    # It qualifies only if it names no square and no move -- otherwise it is
    # commentary on the instruction we just removed, not a habit.
    _tail = sentences[-1] if sentences else ""
    # A habit has to stand on its own. "The same piece on a square that
    # attacks more targets is stronger" names no square and is still
    # commentary on the move just deleted -- it opens with a back-reference
    # to it. feedback_principle_bank_is_filler
    _refers_back = _re.match(r"\s*(it|this|that|those|these|the same)\b",
                             _tail, _re.IGNORECASE)
    if (_tail and _tail not in kept
            and best_san not in _tail
            and not _refers_back
            and not _re.search(r"\b[a-h][1-8]\b", _tail)
            and not _re.search(r"\b[KQRBN][a-h]?x?[a-h][1-8]", _tail)):
        kept.append(_tail)
    out = " ".join(kept).strip()
    # Half a sentence is worse than none: a clause joined by a semicolon or a
    # dash can leave "You played Kxe5;" standing on its own.
    out = _re.sub(r"[;,—-]\s*$", ".", out).strip()
    if out.endswith(";"):
        out = out[:-1] + "."
    return out if len(out.split()) >= 4 else ""


def _what_explains_the_played_move(caption_facts, rule_name, caption):
    """Which clause, if any, told the player what THEIR move did.

    Returns the clause name, or None when the card only named a better move.

    This asks `select_first_match` on the same facts the renderer used, rather
    than re-implementing the predicates or matching the prose. The rule
    renderers (`_r01_render`, `_r12_render`) each build their OWN facts dict,
    so `failure_clause` lands somewhere the card never sees -- which is why
    this could not be read off the decision before.

    Prose matching is not an option. I tried it twice today, two different
    ways, and both scored "Bxf7+ leaves your bishop undefended" and "Qd2 loses
    to Qxf2+" as cards explaining nothing.
    """
    rule = (rule_name or "")
    # Splices and whole rules that speak about the played move by construction.
    for mark, name in (("PLAN_BLOCKED", "plan_blocked"),
                       ("MOVE_UNDONE", "move_undone"),
                       ("BACK_RANK", "back_rank"),
                       ("R01_mate", "mate")):
        if mark in rule:
            return name
    # What the renderer itself recorded, which beats anything inferred.
    recorded = str(caption_facts.get("explains_played_clause") or "").strip()
    if recorded:
        return recorded
    if caption_facts.get("allows_forced_mate"):
        return "allows_forced_mate"
    if str(caption_facts.get("lost_defender_lead_clause") or "").strip():
        return "lost_defender"
    if caption_facts.get("abandoned_guard_shape"):
        return "abandoned_guard"
    if caption_facts.get("played_drops_material") and "drops the" in (caption or ""):
        return "drops_material"
    # And the JSON failure clauses, asked the way the renderer asks them.
    try:
        from services.caption_templates import _load_all, select_first_match
        cfg = (_load_all() or {}).get("R12_blunder") or {}
        key = ("failure_mode_clauses_opp"
               if caption_facts.get("mover_is_user") is False
               else "failure_mode_clauses_user")
        match = select_first_match(cfg.get(key) or [], caption_facts)
        if match and match.get("variant"):
            return str(match["variant"])
    except Exception:
        logger.exception("[explains_played] clause lookup failed")
    return None


def build_move_teaching_decision(
    inputs: MoveInputs,
    state: CrossMoveState,
    *,
    shapes_fired_this_game: Optional[Set[str]] = None,
    bs_recent_window: Optional[List[Set[str]]] = None,
    game_trap_fires: Optional[List[Dict[str, Any]]] = None,
    eval_lookup: Optional[Dict[str, Dict[str, Any]]] = None,
    move_evaluations: Optional[List[Dict[str, Any]]] = None,
    opening_record: Optional[Dict[str, Any]] = None,
    severity_override: Optional[str] = None,
) -> MoveTeachingDecision:
    """B-phase: orchestrate the A1-A9 helpers into a single entry point.

    Mohit "go for phase B" 2026-05-26. PWC calls this instead of the
    six individual helpers it has today. V5 service keeps its
    per-block call points for now (it has additional inline logic
    interleaved with the A-helpers — curriculum detection, blocked-
    own-pawn, eval trajectory — that isn't part of the A-set).

    Auto-propagation contract: any future enrichment block added to
    caption_pipeline.py and called from this function automatically
    reaches PWC with zero changes to live_v5_teaching.

    Calling order mirrors V5 service per-move loop:
      1. extract_facts (base caption_facts dict)
      2. inject_practical_severity_facts (v99 R12 softening source)
      3. inject_opp_side_narration_facts (A3, opp moves only)
      4. inject_opening_context_facts (A4, idx<6 + opening phase)
      5. inject_user_blunder_detector_facts (A1, user blunders only)
      6. inject_em_dash_and_trap_context_facts (A2, user blunders only)
      7. select_shape_pattern_record (A6)
      8. inject_board_state_describer_clause (A7)
      9. render caption (caption_renderer.render_caption_dict)
      10. update_trap_recognition_state (A5, across-move state)
      11. apply_promotion_ladder_dispatch (A9, may overwrite caption)
      12. classify_caption_tier (A8)

    Optional state args are passed by reference so the helpers can
    mutate them in place (shapes_fired_this_game.add(), etc.). When
    None, fresh empty containers are used for THIS call only —
    degrades anti-repeat / once-per-game behaviour. Callers that need
    those semantics (V5 service per-game tracking; PWC per-session
    when wired) supply persistent containers from their own state.

    Returns a MoveTeachingDecision capturing text + visual +
    teaching_meta + state_mutations + debug_facts. Caller decides
    what to persist.
    """
    # Lazy imports to dodge circular dependency on V5 service.
    try:
        from services.caption_facts import extract_facts
    except Exception:
        extract_facts = None  # type: ignore
    try:
        from services.caption_facts_verified import extract_facts_verified
    except Exception:
        extract_facts_verified = None  # type: ignore
    try:
        from services.caption_renderer import render_caption_dict
    except Exception:
        render_caption_dict = None  # type: ignore

    # Feature flag: use Stockfish verification layer
    USE_VERIFIED_FACTS = True

    # ─── State containers (caller-provided OR fresh per-call) ───
    _shapes = shapes_fired_this_game if shapes_fired_this_game is not None else set()
    _bs_window = bs_recent_window if bs_recent_window is not None else []
    _game_trap_fires = game_trap_fires if game_trap_fires is not None else []
    _eval_lookup = eval_lookup if eval_lookup is not None else {}

    # ─── Build chess.Board + chess.Move for the helpers that need them
    try:
        board_before = chess.Board(inputs.fen_before)
        played_move = board_before.parse_san(inputs.played_san)
    except Exception:
        # Bad SAN / FEN — return a no-op decision.
        return MoveTeachingDecision(
            should_skip=True,
            skip_reason=f"invalid SAN or FEN: {inputs.played_san!r}",
        )

    _exact_endgame: Optional[ExactEndgameEvidence] = None
    _exact_endgame_cause: Optional[ExactEndgameCause] = None
    if inputs.exact_endgame_evidence:
        try:
            _exact_endgame = ExactEndgameEvidence.from_contract(
                inputs.exact_endgame_evidence
            )
            if " ".join(_exact_endgame.fen.split()[:4]) != " ".join(
                board_before.fen().split()[:4]
            ):
                raise ValueError("exact evidence belongs to a different position")
            _exact_endgame_cause = build_exact_endgame_cause(
                _exact_endgame,
                played_san=inputs.played_san,
                preferred_best_san=inputs.best_move_san,
            )
            if not (_EXACT_ENDGAME_REVIEW_ENABLED and inputs.mover_is_user):
                _exact_endgame_cause = None
        except Exception:
            logger.warning(
                "[exact_endgame] rejected stale or incomplete evidence on move %s",
                inputs.full_move_number,
            )
            _exact_endgame = None
            _exact_endgame_cause = None

    # ─── 1-2. Base caption_facts + practical severity ─────────────
    practical = classify_severity_practical(
        # The MOVER's own loss, exactly as `canonical` three lines below
        # already does. Its docstring asks for "mover-POV centipawn loss"
        # and was being handed the USER's, which is 0 on an opponent
        # card -- so every opponent move was graded "good" and a 303cp
        # mistake printed as "an inaccuracy".
        int(inputs.cp_loss or 0) if inputs.mover_is_user
        else int(inputs.opp_cp_loss or 0),
        mover_is_user=bool(inputs.mover_is_user),
        mover_is_white=bool(inputs.mover_is_white),
        eval_before_cp=inputs.eval_before_cp,
        eval_after_cp=inputs.eval_after_cp,
    )
    canonical = classify_severity(
        int(inputs.cp_loss or 0) if inputs.mover_is_user else int(inputs.opp_cp_loss or 0),
        mover_is_user=bool(inputs.mover_is_user),
    )

    # --- Best-equals-played + mate dominance (v159, 2026-09-15) ----
    # compute_severity_for_move() carries these for the V5 review path,
    # but this function classifies severity itself and is what PWC calls,
    # so the guards have to hold here too or PWC stays unguarded.
    # Right-or-silent: with no best_move_san we never guess it was best.
    import dataclasses as _dc

    def _norm_san(x: Any) -> str:
        return str(x or "").strip().rstrip("!?+#")

    _best_eq_played = bool(
        _norm_san(inputs.best_move_san)
        and _norm_san(inputs.best_move_san) == _norm_san(inputs.played_san)
    )
    try:
        _b_after = board_before.copy(stack=False)
        _b_after.push(played_move)
        _played_is_mate = _b_after.is_checkmate()
    except Exception:
        _played_is_mate = False

    if _best_eq_played or _played_is_mate:
        if canonical.tier != "good" or practical.practical_tier != "good":
            logger.info(
                "[SEVERITY-SANITY] %s: canonical=%s practical=%s downgraded to "
                "good (best_equals_played=%s, is_mate=%s, is_user=%s)",
                inputs.played_san, canonical.tier, practical.practical_tier,
                _best_eq_played, _played_is_mate, inputs.mover_is_user,
            )
        canonical = _dc.replace(
            canonical,
            tier="good",
            user_facing_tier="good" if inputs.mover_is_user else "context",
        )
        # practical_tier drives R12 variant selection and the shape gate
        # (caption_facts["severity_practical"]), so leaving it on a fault
        # tier would still render fault-framed prose.
        practical = _dc.replace(
            practical, practical_tier="good", canonical_tier="good",
        )

    caption_facts: Dict[str, Any] = {}

    # Try verified facts first (Stockfish-backed), fall back to raw facts
    if USE_VERIFIED_FACTS and extract_facts_verified is not None:
        try:
            caption_facts = extract_facts_verified(
                fen_before=inputs.fen_before,
                played_san=inputs.played_san,
                best_move_san=inputs.best_move_san,
                eval_before_cp=inputs.eval_before_cp,
                eval_after_cp=inputs.eval_after_cp,
                pv_after_played=list(inputs.pv_after_played),
                pv_after_best=list(inputs.pv_after_best),
                move_history_san=list(inputs.move_history_san),
                full_move_number=int(inputs.full_move_number or 0),
                # 2026-07-14 severity-POV fix: pass the mover-POV cp_loss +
                # mover identity instead of letting the wrapper re-derive a
                # white-POV delta (which zeroed every black mover's mistakes
                # and mis-voiced captions).
                cp_loss=int(inputs.cp_loss or 0),
                mover_is_user=bool(inputs.mover_is_user),
                opp_cp_loss=int(inputs.opp_cp_loss or 0),
            )
            logger.debug(f"[caption_pipeline] verified facts: verified={caption_facts.get('verified', False)}")
        except Exception:
            logger.exception("[caption_pipeline] extract_facts_verified failed; falling back")
            caption_facts = {}

    # Fall back to non-verified facts if verification failed or disabled
    if not caption_facts and extract_facts is not None:
        try:
            caption_facts = extract_facts(
                fen_before=inputs.fen_before,
                played_san=inputs.played_san,
                best_move_san=inputs.best_move_san,
                eval_before_cp=inputs.eval_before_cp,
                eval_after_cp=inputs.eval_after_cp,
                cp_loss=int(inputs.cp_loss or 0),
                pv_after_played=list(inputs.pv_after_played),
                pv_after_best=list(inputs.pv_after_best),
                move_history_san=list(inputs.move_history_san),
                full_move_number=int(inputs.full_move_number or 0),
                mover_is_user=bool(inputs.mover_is_user),
                opp_cp_loss=int(inputs.opp_cp_loss or 0),
            )
            # Mark as not verified when using fallback
            caption_facts["verified"] = False
        except Exception:
            logger.exception("[caption_pipeline] extract_facts failed; using empty dict")
            caption_facts = {}

    inject_practical_severity_facts(caption_facts, practical)

    # How bad was THIS mover's move? extract_facts is handed
    # inputs.cp_loss, which is 0 on an opponent card because the
    # opponent's loss travels in opp_cp_loss -- so every gate asking
    # "is this a mistake" read zero and an opponent blunder fell through
    # to the tier that describes a move approvingly. Mohit's
    # game_8e1294767490 move 7 Bf5 lost 320cp and rendered "Your
    # opponent develops the bishop, bringing a new piece into the game".
    #
    # cp_loss itself is deliberately NOT changed: 31 readers depend on
    # it meaning the user's loss. This adds the mover's own loss beside
    # it so a reader can ask the right question explicitly.
    caption_facts["mover_cp_loss"] = abs(int(
        (inputs.cp_loss if inputs.mover_is_user else inputs.opp_cp_loss)
        or 0))
    # A zero on an opponent card can also mean nobody measured the move.
    caption_facts["mover_loss_unknown"] = bool(
        not inputs.mover_is_user and not inputs.opp_cp_loss
        and (inputs.opp_eval_before is None or inputs.opp_eval_after is None))

    # ── Which story is this card? One decision, before any arrow. ──────
    # Mohit 2026-10-07: "when an arrow tells mistake or blunder any side (me or
    # opponent) you should first find out if it's a bad move that opponent can
    # punish or an opportunity lost... once you have that, build on it with my
    # rule." Every builder answers to this verdict instead of each deciding on
    # its own, which is how one card ended up with words about c4 and an arrow
    # for Bb5.
    _story, _story_detail = classify_move_story(
        inputs.fen_before, inputs.played_san,
        list(inputs.pv_after_played or ()), list(inputs.pv_after_best or ()),
        inputs.best_move_san,
        mover_cp_loss=(int(inputs.cp_loss or 0) if inputs.mover_is_user
                       else int(inputs.opp_cp_loss or 0)),
    )
    caption_facts["move_story"] = _story
    caption_facts["move_story_detail"] = _story_detail

    # ─── Forced mate, BEFORE the caption is written ────────────────────
    #
    # Mohit 2026-09-29 on move 31 of d75acb09, a card reading "You played
    # Rad2; Ka3 was the stronger move here -- Rad2 lets Qa1+ come in with
    # check": "caption should clearly mention about check mate."
    #
    # The stored line for that move is ['Qa1+', 'Ra2', 'Qxa2#'] -- the mate is
    # in the card's own data -- and build_verified_line_cause returns
    # lesson_kind='allowed_forced_mate', mate_in=2 for it. The fact was never
    # missing. It was computed AFTER the caption had already been written and
    # attached to candidate_comparison, a different surface, so the sentence
    # fell through to the generic floor and called a forced mate a check.
    #
    # So it moves up here, where the rules can still read it. Computed once
    # and handed to the later call site rather than run twice: it replays two
    # stored lines and runs no engine, but it is not free either.
    exact_line_cause = None
    if inputs.mover_is_user and inputs.best_move_san:
        try:
            exact_line_cause = build_verified_line_cause(
                fen_before=inputs.fen_before,
                played_san=inputs.played_san,
                best_move_san=inputs.best_move_san,
                pv_after_played=tuple(inputs.pv_after_played or ()),
                pv_after_best=tuple(inputs.pv_after_best or ()),
                cp_loss=int(inputs.cp_loss or 0),
            )
        except Exception:
            logger.exception("[caption_pipeline] verified line cause failed")
            exact_line_cause = None
    # No stalemate guard here, deliberately. 13 stored cards read "allows mate
    # in N" about a move after which there are no moves -- but all 132 of those
    # positions carry an EMPTY pv_after_played, because the game ended, so
    # `allowed_forced_mate` cannot be built for them at all. A guard here moved
    # 0 of 132. Those stored claims came from code that no longer exists; the
    # fix for them is a re-render. See
    # test_stalemate_threw_away_the_win.TestWhyNoMateGuardHere.
    if exact_line_cause is not None and exact_line_cause.mate_in:
        if exact_line_cause.lesson_kind == "allowed_forced_mate":
            caption_facts["allows_forced_mate"] = True
            caption_facts["allowed_mate_in"] = int(exact_line_cause.mate_in)
            # The move that starts it, so the sentence can name something the
            # player can find on the board rather than assert "mate" abstractly.
            caption_facts["allowed_mate_first_move"] = exact_line_cause.reply_san
            caption_facts["allowed_mate_word"] = (
                "move" if int(exact_line_cause.mate_in) == 1 else "moves"
            )
        elif exact_line_cause.lesson_kind == "missed_forced_mate":
            caption_facts["missed_forced_mate_line"] = True
            caption_facts["missed_forced_mate_in"] = int(exact_line_cause.mate_in)

    # ─── Order mirrors V5 service per-move loop exactly (verified
    # against game_decryption_v5_service.py callsites — zero-diff
    # depends on this ordering when V5 adopts the central entry).

    # ─── 3. A3 opp-side narration (gates on !is_user + opp_cp>=30) ──
    _coach_line_result = inject_opp_side_narration_facts(
        caption_facts,
        fen_before=inputs.fen_before,
        board=board_before,
        move=played_move,
        move_san=inputs.played_san,
        full_move_number=inputs.full_move_number,
        is_user=bool(inputs.mover_is_user),
        opp_cp_loss=int(inputs.opp_cp_loss or 0),
        eval_lookup=_eval_lookup,
        user_color=inputs.user_color,
        pv_after_played=list(inputs.pv_after_played or []),
    )
    _coach_line_moves: List[str] = []
    _coach_line_length_hint: Optional[int] = None
    # The V5 migration historically dropped this return value. Do not silently
    # activate every old generic opponent line as part of this narrow feature;
    # carry it only for the fully proved five-ply family introduced here.
    if (
        _coach_line_result is not None
        and caption_facts.get("opp_user_reply_unsafe_recapture_pawn_fork")
    ):
        _coach_line_moves = list(_coach_line_result[0])
        _coach_line_length_hint = int(_coach_line_result[1])

    # ─── 3b. PWC coach-move narration facts (2026-05-26 migration off
    # smart_coaching.py per [[one-source-of-truth-for-coaching]]).
    # ─── DATA-RICHNESS AUTO-DERIVATION (Mohit 2026-05-27) ──────────
    # "the things we expose to PWC should be available for review too…
    # so both layers can be data rich." The central layer is the single
    # source: it auto-derives the coach-move + Socratic teaching from
    # each move's INTRINSIC properties, so BOTH review and PWC get the
    # rich output without the caller having to hand in a context flag.
    # PWC can still pass an EXPLICIT context (with v2 intent) to enrich
    # further; when present it wins.
    #
    # coach_move_context: explicit (PWC) OR auto for ANY opponent move
    #   (review narrates opponent's moves like coach moves — Mohit
    #   "treat opponent moves in ALL reviews like coach moves").
    # socratic_context: explicit (PWC) OR auto for user mistakes/blunders
    #   (review shows Socratic teaching on every user mistake).
    _phase_for_ctx = (
        "opening"
        if (max(0, (inputs.full_move_number or 1) - 1) * 2
            + (0 if inputs.mover_is_white else 1)) < 12
        else "middlegame"
    )

    _effective_coach_ctx = inputs.coach_move_context
    if _effective_coach_ctx is None and not inputs.mover_is_user:
        # Opponent move with no explicit PWC context → narrate it.
        # Empty dict signals "narrate, no v2 intent" (R17 terminal
        # variant handles the no-intent case).
        _effective_coach_ctx = {}

    _effective_socratic_ctx = inputs.socratic_context
    if _effective_socratic_ctx is None and inputs.mover_is_user:
        # Respect a caller-downgraded severity (book move / forced
        # recapture → "good") so we don't fire Socratic on non-mistakes.
        # severity_override is a str (V5 passes its downgraded tier);
        # canonical is a SeverityClassification — use its .tier string.
        _canonical_tier = getattr(canonical, "tier", None) or ""
        _eff_sev = (severity_override or _canonical_tier or "").lower()
        # "serious" is a real, distinct tier between "mistake" and
        # "blunder" (services/severity.py) — it was missing here, so a
        # genuine near-blunder silently never qualified for Socratic
        # coaching even when severity_override correctly reported it.
        if _eff_sev in ("mistake", "blunder", "serious"):
            # Derive fundamental_violated from facts already computed
            # by extract_facts (step 1). hanging > missed-tactic > none.
            # Board-proved facts win: they are checked against this position,
            # while the gap is a stored classification of it.
            _fundamental = None
            if caption_facts.get("pieces_now_undefended"):
                _fundamental = "hanging_pieces"
            elif caption_facts.get("missed_tactic_kind"):
                _fundamental = "calculate"
            else:
                # Neither board fact fired. Before falling to the generic
                # variant -- which 86% of Socratic cards used to do -- ask the
                # analyser what it already decided was wrong with this move.
                _fundamental = GAP_TO_FUNDAMENTAL.get(
                    str(inputs.cognitive_gap or "").strip().lower()
                )
            _effective_socratic_ctx = {
                "severity": _eff_sev,
                "fundamental_violated": _fundamental,
                "coach_intent": None,
                "phase": _phase_for_ctx,
                # Carried so inject_socratic_user_facts can fall back to it
                # AFTER its hanging-piece guard. pieces_now_undefended is
                # truthy far more often than a piece is actually hanging on
                # the post-move board, so the guard was demoting most of these
                # moves straight to the generic variant without ever consulting
                # the gap.
                "cognitive_gap": inputs.cognitive_gap,
            }

    # No-op when context (effective) is None. Stamps coach_intent /
    # coach_attack_targets / student_can_exploit for the R17_coach_move
    # templates and the CoachExtras populator.
    inject_coach_move_facts(
        caption_facts,
        board_before=board_before,
        move=played_move,
        user_color=inputs.user_color,
        coach_move_context=_effective_coach_ctx,
        prev_move_san=inputs.prev_move_san,
    )

    # ─── 3c. User-mistake Socratic facts (migration off smart_coaching.
    # generate_smart_user_feedback per [[one-source-of-truth-for-
    # coaching]]). No-op when effective socratic_context is None or
    # severity isn't a mistake/blunder. When active, applies the three
    # pre-routing gates (cp_loss<80, user-addresses-threat, opening
    # theory) and stamps facts for R18_socratic_user_mistake templates.
    inject_socratic_user_facts(
        caption_facts,
        board_before=board_before,
        move=played_move,
        user_color=inputs.user_color,
        cp_loss=int(inputs.cp_loss or 0),
        pv_after_played=list(inputs.pv_after_played or []),
        move_history_san=list(inputs.move_history_san or []),
        user_rating=int(inputs.user_rating or 1200),
        socratic_context=_effective_socratic_ctx,
        allow_fresh_engine_verification=bool(
            inputs.allow_fresh_engine_verification
        ),
    )

    # ─── 4. A4 opening context (gates on idx<6 + opening phase) ──
    _ply_idx = max(0, (inputs.full_move_number or 1) - 1) * 2
    if not inputs.mover_is_white:
        _ply_idx += 1
    _phase = "opening" if _ply_idx < 12 else "middlegame"
    inject_opening_context_facts(
        caption_facts,
        board=board_before,
        move=played_move,
        move_san=inputs.played_san,
        move_index=_ply_idx,
        phase=_phase,
        eco_code=inputs.eco_code,
        opening_name=inputs.opening_name,
        user_color=inputs.user_color,
        prev_move_san=inputs.prev_move_san,
        move_history_san=inputs.move_history_san,
    )

    # ─── 4c. Good-move "why" (R15) — safe deterministic reason for a
    # user best move so it teaches instead of "strongest move here".
    # fb_ba9db31ae393. No-op unless cp_loss==0 and the move IS best.
    inject_good_move_reason_facts(
        caption_facts,
        board_before=board_before,
        move=played_move,
        move_san=inputs.played_san,
        mover_is_user=bool(inputs.mover_is_user),
        cp_loss=int(inputs.cp_loss or 0),
        best_move_san=inputs.best_move_san,
        phase=_phase,
    )

    # ─── 4b. EARLY pre-move shape pass (V5 lines 3391-3408 of orig).
    # Sets caption_facts["shape_pattern_id"] + ["shape_pattern_target_square"]
    # so R12 why-clauses (and the v66 em-dash voice-match in A2) can
    # consume them. The MAIN A6 shape detection (later, post-render)
    # produces shape_pattern_record which is a separate output. The
    # EARLY pass doesn't honour shapes_fired_this_game anti-repeat —
    # it just provides facts for downstream R-rules.
    try:
        from services.shape_layer import select_shape_for_position as _select_shape_early
        _pre_board_early = chess.Board(inputs.fen_before)
        _shape_early = _select_shape_early(
            _pre_board_early,
            eval_data={"best_move_uci": inputs.best_move_uci or ""},
        )
        if _shape_early:
            caption_facts["shape_pattern_id"] = _shape_early.get("pattern_id")
            _sp_targets_early = _shape_early.get("targets") or []
            if _sp_targets_early:
                caption_facts["shape_pattern_target_square"] = _sp_targets_early[0]
    except Exception:
        pass

    # ─── 5. A1 user blunder detectors (gates on user+cp>=100) ────
    inject_user_blunder_detector_facts(
        caption_facts,
        fen_before=inputs.fen_before,
        move_san=inputs.played_san,
        best_move=inputs.best_move_san,
        pv_after_best=list(inputs.pv_after_best),
        move_number=inputs.full_move_number,
        is_user=bool(inputs.mover_is_user),
        cp_loss=int(inputs.cp_loss or 0),
    )

    # ─── 6. A2 em-dash + trap-context (gates on user+cp>=100) ────
    inject_em_dash_and_trap_context_facts(
        caption_facts,
        game_trap_fires=_game_trap_fires,
        best_move=inputs.best_move_san,
        move_san=inputs.played_san,
        is_user=bool(inputs.mover_is_user),
        cp_loss=int(inputs.cp_loss or 0),
        opening_name=inputs.opening_name,
    )

    # ─── 7a. A10 eval-trajectory (gates on user + cp_loss>=100) ──
    inject_eval_trajectory_facts(
        caption_facts,
        move_evaluations=move_evaluations,
        current_move_number=inputs.full_move_number,
        user_color=inputs.user_color,
        is_user=bool(inputs.mover_is_user),
        cp_loss=int(inputs.cp_loss or 0),
    )

    # ─── 7b. A11 curriculum-deviation (gates on user + cp_loss>=30 + fmn<=20) ──
    inject_curriculum_deviation_facts(
        caption_facts,
        move_history_san_excl_current=list(inputs.move_history_san),
        move_san=inputs.played_san,
        user_color=inputs.user_color,
        is_user=bool(inputs.mover_is_user),
        cp_loss=int(inputs.cp_loss or 0),
        full_move_number=inputs.full_move_number,
        fen_before=inputs.fen_before,
        best_move=inputs.best_move_san,
    )

    # ─── 7c. A12 blocked-own-pawn (gates on user blunder + best!=played) ──
    inject_blocked_pawn_facts(
        caption_facts,
        fen_before=inputs.fen_before,
        played_san=inputs.played_san,
        best_move=inputs.best_move_san,
        full_move_number=inputs.full_move_number,
        is_user=bool(inputs.mover_is_user),
        cp_loss=int(inputs.cp_loss or 0),
    )

    # ─── 8. A7 board state describer ─────────────────────────────
    inject_board_state_describer_clause(
        caption_facts,
        fen_before=inputs.fen_before,
        move_san=inputs.played_san,
        user_color=inputs.user_color,
        full_move_number=inputs.full_move_number,
        bs_recent_window=_bs_window,
        bs_window_size=1,
    )

    # NOTE (2026-06-27): a king-safety "why" detector was tried here and REVERTED.
    # Static geometry can prove a king move steps off a check line, but NOT that
    # that's WHY the engine likes it. Engine-verifying its fires showed 2/3 were
    # misattributions (the king move was actually a queen recapture / a check
    # escape that incidentally left a diagonal). Attributing the why of a quiet
    # positional move needs search, not geometry — so we abstain rather than ship
    # a plausible-but-wrong reason. [[feedback_explain_why_recommended_move_good]]
    # [[feedback_query_engine_before_authoring]] [[feedback_diagnose_cause_from_board_not_effect_from_pv]]

    # ─── 9. ASSESSMENT-CONFLICT GATE (2026-06-13 feedback pattern #2) ─
    # fb_f901258f7831 / fb_c7b7be53b387 / fb_05710bfc7125 feedback: coach
    # says "mistake" when severity='good', or vice versa (assessment conflict).
    # Gate: don't render critique caption if cp_loss is below rating-band
    # threshold for the user's rating. Allows concrete-tactic captions (fork,
    # check, capture) through even on low cp_loss, but suppresses bare "is a
    # mistake" when it's not meeting the band's standard.
    #
    # Only applies to USER moves (opp moves always render per suppression).
    # Only suppresses if: (1) user move, (2) no concrete tactic fact fired,
    # (3) cp_loss < band threshold for user's rating.
    _should_gate_low_cp_caption = False
    if (inputs.mover_is_user and inputs.user_rating
            and (int(inputs.cp_loss or 0) or 0) > 0):
        # Band threshold from the single source (rating_resolver, Q1 2026-07-14
        # unification — was an inline ladder duplicating the band boundaries).
        from services.rating_resolver import caption_suppress_threshold_cp
        _rating = int(inputs.user_rating)
        _cp_threshold = caption_suppress_threshold_cp(_rating)

        _cp_loss = int(inputs.cp_loss or 0)
        # Check if the move has a concrete-tactic reason to render despite
        # low cp_loss (fork, check, capture, piece hang, etc.)
        _has_concrete_tactic = (
            caption_facts.get("queen_fork_sub_kind")
            or caption_facts.get("missed_clearance_attack_square")
            or caption_facts.get("attack_with_tempo_piece")
            or caption_facts.get("missed_tactic_kind") == "mate"
            or (caption_facts.get("is_capture") and
                caption_facts.get("captured_piece_type") in ("queen", "rook"))
            or caption_facts.get("opp_reply_san_is_check")
        )

        # Gate: suppress caption if below threshold AND no concrete tactic.
        # BUT never gate a genuine GOOD move (cp_loss < 30, R15 territory) —
        # the gate exists to suppress a false "is a mistake" critique on a
        # sub-threshold INACCURACY, not to silence engine-endorsed good moves.
        # Silencing good moves was the endgame-coverage hole (2026-06-23):
        # 59/354 endgame good moves rendered nothing. Good moves still earn a
        # good-move / tier-floor / principle caption (never-silence). The band's
        # inaccuracy-suppression (cp 30 → threshold) is preserved.
        if (30 <= _cp_loss < _cp_threshold and not _has_concrete_tactic):
            _should_gate_low_cp_caption = True

    # ─── 9. Render caption (caption_renderer) ────────────────────
    caption_payload: Dict[str, Any] = {"caption": "", "rule_name": "R_FALLBACK"}
    if render_caption_dict is not None and not _should_gate_low_cp_caption:
        try:
            rendered = render_caption_dict(caption_facts)
            if isinstance(rendered, dict):
                caption_payload = rendered
        except Exception:
            logger.exception("[caption_pipeline] render_caption_dict failed; using fallback")

    # ─── 9a. Played-took-without-check postfix (Parth fb_0900360fd0e4).
    # When the played move and the best move BOTH capture the same square
    # AND best gives check while played doesn't, the existing why-clause
    # explains why BEST is better; this appends a single sentence
    # explaining what the PLAYED move missed. Keeps the existing rich
    # variants intact (discovered_vac, missed_piece, etc.) and just adds
    # the "why played wrong" tail.
    if (caption_facts.get("played_capture_misses_check")
            and caption_payload.get("caption")
            and inputs.played_san):
        _cap = (caption_payload.get("caption") or "").rstrip()
        if _cap and "took without the check" not in _cap:
            if not _cap.endswith("."):
                _cap += "."
            caption_payload["caption"] = (
                f"{_cap} {inputs.played_san} took without the check, "
                f"so the opponent has time to organise."
            )

    # ─── 9b. v78 universal describer fallback ────────────────────
    # When rendered caption is empty AND board_state_clause was set
    # by A7 AND the move is being CRITIQUED (cp_loss >= 30), use
    # the describer output as the caption. v91 gate prevents the
    # describer from firing on clean moves as the only surface.
    _bs_cp_loss = int(
        inputs.cp_loss if inputs.mover_is_user else (inputs.opp_cp_loss or 0)
    ) or 0
    if (
        caption_payload
        and not (caption_payload.get("caption") or "").strip()
        and (caption_facts.get("board_state_clause") or "").strip()
        and _bs_cp_loss >= 30
    ):
        _bs_text = caption_facts["board_state_clause"].strip()
        # Mohit 2026-05-28 (game 2d7ade57 m31 Rxf4 cp_loss=8774): when R12
        # can't render (e.g. no best_move available — last move of game)
        # this fallback used to produce "Rxf4. Your queen on c7 is the only
        # piece doing anything." with zero severity framing — a blunder
        # rendered like a neutral observation. Prefix with the same
        # severity_phrase R12 would have used when severity is mistake or
        # worse, so the gravity isn't swallowed by the bs commentary.
        _bs_severity = (caption_facts.get("severity_practical") or "").lower()
        _bs_severity_phrases = {
            "blunder": "is a major blunder",
            "serious": "is a serious mistake",
            "mistake": "is a mistake",
        }
        _bs_severity_phrase = _bs_severity_phrases.get(_bs_severity, "")
        if inputs.mover_is_user and _bs_severity_phrase:
            caption_payload["caption"] = f"{inputs.played_san} {_bs_severity_phrase}. {_bs_text}"
        else:
            caption_payload["caption"] = f"{inputs.played_san}. {_bs_text}"
        caption_payload["rule_name"] = "R16_board_state_fallback"

    # ─── 9c. Principle suppression + cue-pick ────────────────────
    # Mohit "central layer" 2026-05-26: moved from V5 service inline
    # block (game_decryption_v5_service.py per-move loop, post-render).
    # Both callers go through identical suppression/cue-pick logic.
    #
    # Policies (catalog.suppress):
    #   once_per_move       — no game-state filter (default)
    #   once_per_state_key  — re-arms when state_key changes
    #   once_per_game       — fires exactly once across the game
    #   once_per_state_entry — DEPRECATED; treated as once_per_game
    #
    # cue_absent is GATED on cp_loss >= 30 (otherwise principle
    # didn't apply — engine endorsed the move).
    principle_cue = ""
    principle_id_used: Optional[str] = None
    _fired_principles_added: Set[str] = set()
    _fired_state_keys_added: Set[Tuple] = set()
    try:
        from services.caption_principles import PRINCIPLES as _CAPTION_PRINCIPLES
        _PRINCIPLES_BY_ID = {
            p["id"]: p for p in _CAPTION_PRINCIPLES
            if isinstance(p, dict) and p.get("id")
        }
    except Exception:
        _PRINCIPLES_BY_ID = {}

    if _PRINCIPLES_BY_ID:
        raw_principles = caption_facts.get("principles_violated") or []
        try:
            from services.detector_quality import (
                QualitySurface as _QualitySurface,
                can_influence as _can_detector_influence,
                grade_for as _detector_grade_for,
                principle_quality_id as _principle_quality_id,
            )
            _authorized_principles = []
            _shadow_principles = []
            for _raw_ev in raw_principles:
                _raw_pid = _raw_ev.get("principle_id")
                _quality_id = _principle_quality_id(_raw_pid or "")
                _annotated = dict(_raw_ev)
                _annotated["detector_quality_id"] = _quality_id
                _annotated["detector_quality_grade"] = _detector_grade_for(
                    _quality_id
                ).value
                if _can_detector_influence(
                    _quality_id, _QualitySurface.CAPTION
                ):
                    _authorized_principles.append(_annotated)
                else:
                    _shadow_principles.append(_annotated)
            raw_principles = _authorized_principles
            if _shadow_principles:
                _quality_shadow = caption_facts.setdefault(
                    "detector_quality_shadow", {}
                )
                _quality_shadow["principles_violated"] = _shadow_principles
        except Exception:
            _quality_shadow = caption_facts.setdefault(
                "detector_quality_shadow", {}
            )
            _quality_shadow["principles_violated"] = list(raw_principles)
            raw_principles = []
        caption_principles_violated: List[Dict[str, Any]] = []
        for _ev in raw_principles:
            _pid = _ev.get("principle_id")
            if not _pid:
                continue
            _entry = _PRINCIPLES_BY_ID.get(_pid, {})
            _suppress = _entry.get("suppress", "once_per_move")
            if _suppress == "once_per_game" or _suppress == "once_per_state_entry":
                if _pid in state.fired_principles:
                    continue
            elif _suppress == "once_per_state_key":
                _sk = _ev.get("state_key")
                if _sk is None:
                    if _pid in state.fired_principles:
                        continue
                else:
                    if _sk in state.fired_state_keys:
                        continue
                    _fired_state_keys_added.add(_sk)
            caption_principles_violated.append(_ev)
            _fired_principles_added.add(_pid)
        caption_facts["principles_violated"] = caption_principles_violated

        if caption_principles_violated:
            sorted_pv = sorted(
                caption_principles_violated,
                key=lambda ev: _PRINCIPLES_BY_ID.get(
                    ev.get("principle_id") or "", {}
                ).get("priority", 99),
            )
            _top = sorted_pv[0]
            _top_pid = _top.get("principle_id")
            _entry = _PRINCIPLES_BY_ID.get(_top_pid, {}) if _top_pid else {}
            _endorsement = _top.get("engine_endorsement", "absent")
            _cue_key = {
                "best": "cue_best",
                "top_n": "cue_top_n",
                "absent": "cue_absent",
            }.get(_endorsement, "cue_absent")
            _played_cp_loss_cue = int(
                inputs.cp_loss if inputs.mover_is_user else (inputs.opp_cp_loss or 0)
            ) or 0
            # On a GOOD move (cp<30) only fire a principle that AFFIRMS the played
            # move (the move is in the principle's aligned set). A CORRECTIVE
            # principle — player did something other than the principle's move —
            # contradicts a move the engine endorsed: e.g. OP_NOT_CASTLED firing
            # "Castle now. O-O is the top engine pick." on Nd2 (cp0, itself best).
            # Affirming principles (END_KING_ACTIVE on the king step, a played pin)
            # still fire. 2026-06-23.
            _aligned_off = [str(a) for a in (_top.get("aligned_moves_offered") or [])]
            _played_norm = (inputs.played_san or "").replace("+", "").replace("#", "")
            _played_affirms = any(
                _played_norm == a.replace("+", "").replace("#", "") for a in _aligned_off
            )
            if _played_cp_loss_cue < 30 and not _played_affirms:
                # corrective principle on an engine-endorsed move — suppress.
                pass
            elif _endorsement == "absent" and _played_cp_loss_cue < 30:
                pass
            else:
                principle_cue = _entry.get(_cue_key) or _entry.get("cue_absent") or ""
                # A predicate may build a POSITION-SPECIFIC, board-verified why
                # (e.g. PAWN_PUSH_TRAPS_OWN_ROOK names the trapped rook + the
                # opponent's plan) — prefer it over the static principle cue.
                _why_text = (_top.get("evidence") or {}).get("why_text")
                if _why_text:
                    principle_cue = _why_text
                principle_id_used = _top_pid
    # This exact proof family has a longer six-move resolution. Keep the
    # diagnosis readable and carry the reusable lesson in Review's existing
    # teaching-cue surface; the full proof remains available as board replay.
    if (
        caption_facts.get("opp_user_reply_unsafe_recapture_pawn_fork")
        and caption_facts.get("opp_unsafe_recapture_pawn_fork_proof")
    ):
        principle_cue = (
            "When a piece recaptures, check whether a pawn can attack two "
            "pieces at once."
        )
        principle_id_used = "TAC_FORK_PATTERN"

    if principle_cue:
        caption_facts["principle_cue"] = principle_cue
    if principle_id_used:
        caption_facts["principle_id_used"] = principle_id_used

    # ─── 9d. A6 shape pattern selection (post-push board) ────────
    # V5 service runs this AFTER board.push(move). We construct
    # post_move_board here from board_before + played_move.
    try:
        post_move_board = board_before.copy()
        post_move_board.push(played_move)
    except Exception:
        post_move_board = board_before
    # State-threading parity with V5 inline. V5's A6 call site has
    # `prev_move` local that's been reassigned to `move` (current)
    # at line 3666 BEFORE A6 fires at line 3678 — so V5's
    # `prev_move=prev_move` is effectively `prev_move=current_move`.
    # The shape detector's pre-move branch uses this as a context hint;
    # passing played_move replicates V5 inline behaviour.
    _shape_eval_data = {"best_move_uci": inputs.best_move_uci or ""}
    _shape_gate_severity = severity_override if severity_override else canonical.user_facing_tier
    shape_pattern_record = select_shape_pattern_record(
        fen_before=inputs.fen_before,
        board=post_move_board,
        move=played_move,
        move_san=inputs.played_san,
        prev_move=played_move,
        eval_data=_shape_eval_data,
        pv_after_played=list(inputs.pv_after_played),
        severity=_shape_gate_severity,
        full_move_number=inputs.full_move_number,
        shapes_fired_this_game=_shapes,
    )

    # ─── 10. A5 trap recognition state machine ───────────────────
    _played_so_far = list(inputs.move_history_san) + [inputs.played_san]
    trap_record, new_active_trap, new_setup_completed, new_step_cursor = (
        update_trap_recognition_state(
            played_san_so_far=_played_so_far,
            move_san=inputs.played_san,
            is_user=bool(inputs.mover_is_user),
            user_color=inputs.user_color,
            full_move_number=inputs.full_move_number,
            active_trap=state.active_trap,
            active_trap_setup_completed_by_user=state.active_trap_setup_completed_by_user,
            active_trap_step_cursor=state.active_trap_step_cursor,
        )
    )

    # What the game did after the bait was taken. Only a finished game's review
    # knows the rest of the game; live coaching leaves it out.
    if (trap_record and trap_record.get("bait_taken")
            and inputs.game_san_after is not None):
        try:
            from services.trap_recognition import trap_outcome
            trap_record["outcome"] = trap_outcome(
                trap_record.get("trap") or {}, int(trap_record.get("grab_ply") or 0),
                list(inputs.game_san_after))
        except Exception as _to_exc:                       # noqa: BLE001
            logger.info(f"[trap] outcome failed m{inputs.full_move_number}: {_to_exc}")

    # ─── 11. A9 promotion ladder dispatch ────────────────────────
    apply_promotion_ladder_dispatch(
        caption_payload=caption_payload,
        caption_facts=caption_facts,
        trap_record=trap_record,
        opening_record=opening_record,  # V5 passes via kwarg; PWC passes None
        shape_pattern_record=shape_pattern_record,
        move_san=inputs.played_san,
        is_user=bool(inputs.mover_is_user),
        cp_loss=int(inputs.cp_loss or 0),
        best_move=inputs.best_move_san,
        principle_cue=caption_facts.get("principle_cue") or "",
        principle_id_used=caption_facts.get("principle_id_used"),
        full_move_number=inputs.full_move_number,
    )

    # ─── Trap visualisation on OUR move (2026-09-16) ────────────────
    # Mohit: "I would like arrows to start showing up when it's our move ...
    # before b4, show the knight trapping square or other squares ... any
    # piece that gets trapped should do this."
    #
    # The trap was only ever described on the OPPONENT's mistake card, in
    # words, after the fact. The lesson lands on the move the player actually
    # makes, so the same detector now runs on OUR played move and the card
    # SHOWS the cage: one arrow from each of our pieces to each square the
    # trapped piece can still reach, plus the trapping move itself. Words then
    # only have to carry what the board cannot show.
    #
    # Piece-agnostic by construction — the detector already skips only pawns
    # and kings, so a trapped queen, rook or bishop draws the same picture.
    try:
        from services.caption_facts import (
            _recommended_move_traps_piece as _rmtp_own,
        )
        _own_trap = _rmtp_own(board_before, played_move)
    except Exception:
        _own_trap = None
    # Arrows must agree with the words. cxb4 rebuilds the same cage as b4, so
    # the trap facts fire again — but _trap_caption deliberately stays silent
    # the second time, which left a full trap drawn under a caption about an
    # even trade. Draw the cage only on the card whose caption is about it.
    # Arrows must agree with the words, and the words are decided downstream:
    # the distilled caption (facts:traps_piece) is substituted into the card
    # AFTER this function returns, so neither caption_payload["rule_name"] nor
    # its caption text is usable as a gate here — trying both silently deleted
    # the whole cage. So apply the SAME rule _trap_caption applies, against the
    # same history, and the two stay in step by construction: if our previous
    # move already trapped this piece on this square, that card owns the
    # lesson and this one draws nothing.
    if _own_trap:
        _hist = list(inputs.move_history_san or [])
        if len(_hist) >= 2:
            try:
                _pb = chess.Board()
                for _san in _hist[:-2]:
                    _pb.push_san(_san)
                _pm = _pb.parse_san(_hist[-2])
                _pt = _rmtp_own(_pb, _pm)
                if (_pt and _pt.get("square") == _own_trap.get("square")
                        and _pt.get("piece") == _own_trap.get("piece")):
                    _own_trap = None
            except Exception:
                pass
    if _own_trap:
        caption_facts["played_move_traps_piece"] = True
        caption_facts["played_trapped_piece"] = _own_trap["piece"]
        caption_facts["played_trapped_square"] = _own_trap["square"]
        caption_facts["played_trapped_escape_count"] = _own_trap["escape_count"]
        caption_facts["played_trapped_on_rim"] = _own_trap.get("on_rim")
        caption_facts["played_trapped_evidence"] = _own_trap.get("escape_evidence") or []
        caption_facts["played_trapped_blocked_by_own"] = _own_trap.get("blocked_by_own") or []

        # THREE colours, three meanings — the picture has to teach, not just
        # decorate. Mohit on the first version: "it should also create L
        # arrows, right? like where are knight possible moves". Showing only
        # our attackers said "these squares are covered" without ever showing
        # that they ARE the piece's squares, which is the whole lesson.
        #
        #   green  b4 -> a5   the move you played, and what it attacks
        #   yellow a5 -> c6   every square the piece can still reach (its
        #                     L-shapes, for a knight — the geometry the cue
        #                     talks about)
        #   red    d5 -> c6   your piece covering that square
        #
        # Ours are prepended so the dedupe keeps OUR colour when an existing
        # rule already drew the same from/to pair (b4->a5 was rendering red
        # because a pre-existing arrow won the tie).
        _trap_arrows = []
        _target = _own_trap["square"]
        _attacker_sq = _own_trap.get("attacker_square") or ""
        _evidence = _own_trap.get("escape_evidence") or []

        # Mohit 2026-09-17 called the geometry "terrible ... it kills the
        # experience", and the suppression added then dropped every arrow that
        # was not tagged -- including this cage, which he had ASKED for a day
        # earlier ("whenever a piece is trapped I want arrows to print out all
        # the positions that piece had"). The cage was never the problem; it
        # was ungoverned.
        #
        # Measured over 500 games, 241 trapped-piece cards: the cage draws a
        # median of 4 arrows and 41% draw just 3, but the tail runs to 41. The
        # victim has exactly ONE escape square on 54% of them, and <=4 on 88%.
        # So the clutter is a tail, not the shape.
        #
        # Above 4 escape squares we ABSTAIN rather than truncate. A cut-off
        # cage is not a smaller lesson, it is a false one -- it shows "here are
        # its squares" while hiding some -- and a piece with six flight squares
        # does not read as trapped anyway. Losing a proof beats showing a
        # misleading one.
        _MAX_ESCAPES = 4
        _CAP = 6
        if len(_evidence) > _MAX_ESCAPES:
            _trap_arrows = []
        else:
            if _attacker_sq:
                _trap_arrows.append({
                    "from": _attacker_sq, "to": _target,
                    "color": "green", "teach": True,
                })
            # The victim's own moves are the shape, so they go before the
            # coverers and are never squeezed out by them.
            for _ev in _evidence:
                _sq = _ev.get("square")
                if _sq:
                    _trap_arrows.append({
                        "from": _target, "to": _sq,
                        "color": "yellow", "teach": True,
                    })
            # Then who covers each one, filling whatever room is left.
            for _ev in _evidence:
                _sq = _ev.get("square")
                for _cov in (_ev.get("covered_by") or []):
                    if len(_trap_arrows) >= _CAP:
                        break
                    _trap_arrows.append({
                        "from": _cov, "to": _sq,
                        "color": "red", "teach": True,
                    })

        _arrows = _trap_arrows + list(caption_payload.get("arrows") or [])
        _high = list(caption_payload.get("highlight_squares") or [])
        for _sq in [_target] + [e.get("square") for e in _evidence]:
            if _sq and _sq not in _high:
                _high.append(_sq)

        # Dedupe: a rule may already have drawn the trapping move. First wins,
        # and ours are first.
        _seen_pairs = set()
        _deduped = []
        for _a in _arrows:
            if not (_a.get("from") and _a.get("to")):
                continue
            _key = (_a["from"], _a["to"])
            if _key in _seen_pairs:
                continue
            _seen_pairs.add(_key)
            _deduped.append(_a)
        caption_payload["arrows"] = _deduped
        caption_payload["highlight_squares"] = _high

    # ─── Board-verified teaching cue (2026-09-16) ───────────────────
    # principle_cue is the amber "how to spot it next time" line the review
    # card renders (GameDecryptionV5.jsx:1784). It has been EMPTY on every
    # card since v139 — measured 0% across v139..v159 on 3,605 mistake cards
    # vs 39% at v135 — because all 35 catalog principles are graded shadow
    # (34) or disabled (1), so can_influence(.., CAPTION) is False for every
    # one of them. Captions became pure diagnosis: correct about what
    # happened, silent about how to see it coming.
    #
    # DELIBERATELY SET AFTER THE PROMOTION LADDER. R_PROMOTED_principle.json
    # renders "{move_san}. {principle_cue}" and overwrites the caption when a
    # principle is present. That rule was dormant only because the cue was
    # always empty; setting the cue earlier re-activated it and replaced a
    # real caption with the cue text ("h3. Next time: after you pick a
    # move..."), duplicating the amber line and losing the description. This
    # cue is for the teaching line only — it must never become the caption.
    #
    # Only two families fire, both naming a SPECIFIC verified piece. The
    # generic "a capture exists" / "a fork exists" facts are deliberately NOT
    # used: measured base rates say a loose piece is present in 99.7% of
    # positions and a forcing move in 82.1%, so a cue keyed on them attaches
    # to cards where it is not the lesson — observed on a free-rook capture
    # and on an even recapture. Right-or-silent beats a cue that is merely
    # true.
    # The fact being TRUE is not enough — it must be what THIS card is about.
    # opp_reply_traps_piece stayed true on the move after the trap was
    # diagnosed, so an even-trade card ("Bxb4 takes your pawn, but your pawn
    # can take back") was given "count the squares it can come back to — this
    # knight had 3". The rendered caption is the evidence that the card is
    # about that piece: require its square to appear in the text.
    _rendered_caption = (caption_payload.get("caption") or "")

    def _card_is_about(square: Any) -> bool:
        sq = str(square or "").strip()
        return bool(sq) and sq in _rendered_caption

    if not (caption_facts.get("principle_cue") or "").strip():
        _f = caption_facts
        # OUR move trapped something: the caption names the cage and the arrows
        # draw it, so the cue carries only the geometry that generalises.
        if _f.get("played_move_traps_piece") and _f.get("played_trapped_piece"):
            _f = dict(_f)
            _f["opp_trapped_piece"] = caption_facts.get("played_trapped_piece")
            _f["opp_trapped_square"] = caption_facts.get("played_trapped_square")
            _f["opp_trapped_on_rim"] = caption_facts.get("played_trapped_on_rim")
            _f["opp_reply_traps_piece"] = True
        if (_f.get("opp_reply_traps_piece") and _f.get("opp_trapped_piece")
                and (caption_facts.get("played_move_traps_piece")
                     or (_card_is_about(_f.get("opp_trapped_square"))
                         # Naming the square is not enough: a pinned queen
                         # is not a trapped one.
                         and _re_pb.search(r"\btrap|\bnowhere\b|no safe square|\bescape",
                                           _rendered_caption)))):
            # Teach the GEOMETRY, not a counting chore. "Count its escape
            # squares" is bookkeeping — slow, mechanical, and it transfers
            # nothing. What transfers is the shape that MAKES the count small,
            # because then you recognise it instead of counting it: a knight
            # moves in an L and an L needs room on two sides, so the edge of
            # the board eats half of them.
            _piece = str(_f.get("opp_trapped_piece") or "piece").lower()
            _sq = str(_f.get("opp_trapped_square") or "")
            _rim = bool(_f.get("opp_trapped_on_rim"))
            _corner = _sq in ("a1", "a8", "h1", "h8")
            if _piece == "knight" and _corner:
                _cue = ("A knight moves in an L, and every L needs room on two "
                        "sides. In the corner only two still fit on the board — "
                        "a corner knight is nearly always trappable.")
            elif _piece == "knight" and _rim:
                _cue = ("A knight moves in an L, and every L needs room on two "
                        "sides. On the edge half of them run off the board — "
                        "eight squares become four. That is why rim knights get "
                        "trapped.")
            elif _piece == "knight":
                _cue = ("A knight in the centre has eight L-squares. When they "
                        "are all covered, something took them away — find what, "
                        "and the same trap works again.")
            elif _piece == "queen":
                _cue = ("Even a queen can be trapped. Before she goes deep, "
                        "look for her way back, not only at the target.")
            elif _piece == "bishop":
                _cue = ("A bishop only ever sees one colour. Enemy pawns fixed on "
                        "that colour can take every square it owns at once.")
            elif _piece == "rook":
                _cue = ("A rook needs an open file or rank. Parked behind its own "
                        "pawns it has almost nowhere to run.")
            else:
                _cue = ("A piece deep in enemy territory needs a way back — check "
                        "the retreat squares before the attack ones.")
            caption_facts["principle_cue"] = _cue
            caption_facts["principle_id_used"] = "TAC_TRAPPED_PIECE"
            # Anchor square, re-checked by the caller against the FINAL
            # caption. V5 can swap in a distilled/facts caption after this
            # decision returns (rule facts:opp_trade on game c7f3400f m12),
            # so the text checked here is not always the text shown.
            caption_facts["principle_cue_anchor_square"] = _f.get("opp_trapped_square")
        elif (_f.get("opp_reply_exposes_undefended") and _f.get("opp_undefended_piece")
                and _card_is_about(_f.get("opp_undefended_square"))):
            caption_facts["principle_cue"] = (
                "A recapture removes a defender as well as a piece. The square "
                "that was guarded twice is often guarded once after the trade — "
                "look at what is left holding it, not at what was taken."
            )
            caption_facts["principle_id_used"] = "TAC_HANGING_PIECE"
            caption_facts["principle_cue_anchor_square"] = _f.get("opp_undefended_square")

    # ─── 11b. Board-grounding verifier (Mohit 2026-05-30) ───────────
    # Run Phase 1 of content_correctness_audit on the rendered caption
    # against the post-played-move FEN. Catches:
    #   • piece-on-square hallucinations ("your queen on a7" when queen
    #     isn't on a7)
    #   • wrong piece type at named square
    #   • wrong-color attribution ("your" vs "their")
    #   • illegal "Played X" SAN claims
    # Does NOT catch semantic claims ("X attacks Y" / counterfactual
    # framing) — Phase 2 with engine would be needed for those.
    # On verify-fail: recover with a stripped severity caption rather
    # than going silent ([[no-hollow-coverage]] is about avoiding fake
    # explanations, not avoiding all output — Mohit 2026-05-30: "captions
    # correct, not silent"). Telemetry: log the failed caption + reason
    # so we can iterate on the templates that hallucinate.
    _verifier_telemetry: Optional[Dict[str, Any]] = None
    try:
        _verifier_telemetry = _verify_and_recover_caption(
            caption_payload=caption_payload,
            fen_before=inputs.fen_before,
            played_move=played_move,
            user_color=inputs.user_color,
            played_san=inputs.played_san,
            best_move_san=inputs.best_move_san,
            pv_after_best=list(inputs.pv_after_best or []),
            severity_practical=practical.practical_tier,
            mover_is_user=bool(inputs.mover_is_user),
            pv_after_played=list(inputs.pv_after_played or []),
        )
        caption_facts["caption_verification"] = _verifier_telemetry
    except Exception as _ver_exc:
        # Defensive: verifier MUST NOT break caption rendering. Any
        # exception logs + the original caption survives unchanged.
        logger.warning(
            f"[caption_verifier] crashed on move {inputs.full_move_number}: "
            f"{_ver_exc!r} — leaving caption unchanged"
        )

    if "caption_verification" not in caption_facts:
        caption_facts["caption_verification"] = {
            "verdict": "not_run",
            "reason": "pipeline_exception",
        }

    # v104 (Mohit 2026-06-03) — floor teaching principle for bare shell.
    # Runs BEFORE tier classification so the enriched caption gets the
    # right tier assignment.
    try:
        _pcue = caption_facts.get("principle_cue") or ""
        _cap_now = caption_payload.get("caption") or ""
        if _pcue and inputs.mover_is_user and _SHELL_RE.match(_cap_now.strip()):
            # A fired failure-mode predicate (e.g. END_THREW_WON_PAWN_PUSH) carries
            # a real, position-relevant principle — prefer it over the generic
            # principle_bank floor on a bare-shell caption. [[principle-bank-is-filler]]
            if not _cap_now.endswith("."):
                _cap_now += "."
            caption_payload["caption"] = f"{_cap_now} {_pcue}"
        else:
            caption_payload["caption"] = _maybe_append_floor_principle(
                _cap_now,
                inputs.full_move_number,
                inputs.mover_is_user,
                inputs.fen_before,
            )
    except Exception as _pb_exc:
        logger.warning(f"[principle_bank] inject failed m{inputs.full_move_number}: {_pb_exc!r}")

    # ─── 11b2. WHY-BAD enrichment (one place) ────────────────────
    # A quiet move that DROPS material (e.g. Bc5 -> Nxc5) is often routed away
    # from R12's failure clauses (it's classified by its quiet/developing nature),
    # so it lands a bare "{played} is a mistake. {best} was better. {principle}"
    # with no reason the played move was bad. When the move is SEE-verified to drop
    # material and the caption carries no why-bad yet, splice the concrete reason
    # into the severity sentence. feedback_mistake_must_explain_why. 2026-06-23.
    try:
        # Every card whose reply wins material on one square gets a sentence --
        # the NET decides which sentence, never whether there is one. Mohit,
        # 2026-10-22, on the first version of this guard, which suppressed the
        # 3,267 cards where the material comes back: "why the hell silenced,
        # why don't you fix things right way? it should tell what it really
        # is... we are not live, so we have to fix things, not silence them."
        if (inputs.mover_is_user
                and caption_facts.get("played_material_story")
                and caption_facts.get("played_drops_piece")
                and caption_facts.get("played_drops_to_san")):
            _cap_wb2 = caption_payload.get("caption") or ""
            _has_whybad = _re_pb.search(
                r"(loses to |lets \S+ (win|capture)|allows \S+ (fork|pin|skew)|"
                r"walks into |drops the |\bhangs\b|win your \w+ on|forking your|"
                r"losing material|loses material in the trade|undefended)",
                _cap_wb2, _re_pb.I)
            _sev_m = _re_pb.search(
                _re_pb.escape(inputs.played_san or "")
                + r" is an? (?:mistake|major blunder|serious mistake|inaccuracy)",
                _cap_wb2)
            if not _has_whybad and _sev_m:
                _story = caption_facts.get("played_material_story")
                _pc = caption_facts["played_drops_piece"]
                _to = caption_facts["played_drops_to_san"]
                _net = caption_facts.get("played_material_net_pawns")
                if _story == "drops":
                    _why = f"it drops the {_pc} after {_to}"
                elif _story == "trades":
                    _why = (f"it gives up the {_pc} after {_to}, and the "
                            f"material comes back even")
                else:
                    # We come out AHEAD on material and the move is still a
                    # mistake, so material is not the story. Say that plainly
                    # rather than claim a loss the line refutes.
                    _why = (f"it gives up the {_pc} after {_to} — you win that "
                            f"material back, so the problem here is the "
                            f"position, not the count")
                _drop = f"{_sev_m.group(0)} — {_why}"
                caption_payload["caption"] = (
                    _cap_wb2[:_sev_m.start()] + _drop + _cap_wb2[_sev_m.end():])
    except Exception as _wbad_exc:
        logger.warning(f"[why_bad] enrich failed m{inputs.full_move_number}: {_wbad_exc!r}")

    # ─── 11b3. WHY-BAD enrichment: king left in the centre (one place) ───
    # "Missed-best" mistakes where the engine's best move was to CASTLE and the
    # player didn't: the concrete downside is the king stranded in the centre.
    # Fires ONLY when verifiably true — the king is still on its home square (e1/
    # e8) past the opening — never as generic "you missed castling" filler.
    # Verified by narrator_claim_verifier._check_king_center. 2026-06-25.
    try:
        _best_cc = (inputs.best_move_san or "").replace("0", "O")
        if (inputs.mover_is_user and _best_cc in ("O-O", "O-O-O")
                and (inputs.full_move_number or 0) >= 7):
            _cap_cc = caption_payload.get("caption") or ""
            _has_wb_cc = _re_pb.search(
                r"(loses to |lets \S+ (win|capture)|allows |walks into |drops the |"
                r"\bhangs\b|win your \w+ on|losing material|in the cent(er|re)|"
                r"from defending)", _cap_cc, _re_pb.I)
            _sev_cc = _re_pb.search(
                _re_pb.escape(inputs.played_san or "")
                + r" is an? (?:mistake|major blunder|serious mistake|inaccuracy)", _cap_cc)
            if not _has_wb_cc and _sev_cc:
                _bcc = chess.Board(inputs.fen_before)
                _bcc.push_san(inputs.played_san)
                _mc = chess.WHITE if inputs.mover_is_white else chess.BLACK
                _home = chess.E1 if _mc == chess.WHITE else chess.E8
                if _bcc.king(_mc) == _home:
                    _cc_drop = f"{_sev_cc.group(0)} — it leaves your king in the center"
                    caption_payload["caption"] = (
                        _cap_cc[:_sev_cc.start()] + _cc_drop + _cap_cc[_sev_cc.end():])
    except Exception as _cc_exc:
        logger.warning(f"[why_bad_kingcenter] enrich failed m{inputs.full_move_number}: {_cc_exc!r}")

    # ─── 11c. WHY-BETTER append (one place) ──────────────────────
    # Law: every recommended move needs its WHY (feedback_explain_why_recommended_
    # move_good). The R12 cascade names "{best} was better" but only some variants
    # attach the reason; the rest end bare or with a generic board-state note. Append
    # the board-verified best_move_why HERE in ONE place — fixing every variant at
    # once and auto-carrying future why extensions. Only fires when a real why is
    # available (right-or-silent) and the clause has no why yet. 2026-06-23.
    try:
        _bw = (caption_facts.get("best_move_why") or "").strip()
        _bm = (inputs.best_move_san or "").strip()
        if _bw and _bm and inputs.mover_is_user:
            _cap_wb = caption_payload.get("caption") or ""
            # Cover every measured generic recommendation shell, not only the
            # oldest exact "was better" wording.  The replacement is allowed
            # only because best_move_why is a strict board-derived fact.
            _wb_pat = (
                _re_pb.escape(_bm)
                + r" (?:was (?:the )?(?:better|stronger) move(?: here)?|"
                  r"was better|would have made things harder for your opponent)"
                  r"(?P<reason>\s*[—-]\s*[^.]*)?\."
            )
            _wb_m = _re_pb.search(_wb_pat, _cap_wb)
            # Skip when the shell ALREADY carries a reason, whatever it opens
            # with. The old guard tested for the literal " — it ", so a clause
            # beginning "it's" slipped through the space and was overwritten --
            # which is why "it's the textbook refutation in the Fried Liver
            # Attack" never reached a card: 4 of 17,689 stored reviews name a
            # trap, and 302 of 305 games where the player held the punishment
            # say nothing. 12 of the 37 authored user why-clauses do not start
            # with "it " and were all being replaced by the generic one:
            # curriculum deviation, knight-on-rim, queen-chased, un-developing,
            # blocks-pawn, position-already-losing, and the trap punishment.
            _wb_existing = (_wb_m.group("reason") or "").strip(" —-") if _wb_m else ""
            if _wb_m and not _wb_existing:
                caption_payload["caption"] = (
                    _cap_wb[:_wb_m.start()]
                    + f"{_bm} was better — it {_bw}."
                    + _cap_wb[_wb_m.end():]
                )
    except Exception as _wb_exc:
        logger.warning(f"[why_better] append failed m{inputs.full_move_number}: {_wb_exc!r}")

    # ─── 11d. PIN CONTEXT — the crux the caption kept missing ──────
    # When the user's mistake happens with one of their pieces ABSOLUTELY pinned to
    # their king, that pin is usually THE point (why the piece is fragile, why the move
    # fails). Prepend it before the single final truth boundary. The pin is first
    # derived with detect_relevant_king_pin (is_pinned + the pin ray), then the complete
    # rendered sentence is independently checked with every other chess claim. Mohit
    # 2026-07-01 (m9: the
    # e5 knight was pinned to the king; caption said only "d6 defends it").
    # docs/reasoning_correctness_scope.md
    try:
        if inputs.mover_is_user and abs(int(inputs.cp_loss or 0)) >= 100 and inputs.played_san:
            from services.caption_facts import detect_relevant_king_pin as _drkp
            _pb = chess.Board(inputs.fen_before)
            _pm = _pb.parse_san(inputs.played_san)
            _bm2 = _pb.parse_san(inputs.best_move_san) if inputs.best_move_san else None
            _pin = _drkp(_pb, _pb.turn, _pm, _bm2)
            if _pin:
                _pin_clause = (
                    f"Your {_pin['piece']} on {_pin['square']} is pinned to your king by "
                    f"the {_pin['pinner_piece']} on {_pin['pinner_square']}."
                )
                _existing = (caption_payload.get("caption") or "").strip()
                if "pinned to your king" not in _existing.lower():
                    caption_payload["caption"] = (_pin_clause + " " + _existing).strip()
                    caption_facts["user_king_pin"] = _pin
    except Exception as _pin_exc:
        logger.warning(f"[king_pin] m{inputs.full_move_number}: {_pin_exc!r}")

    # ─── 12. A8 caption tier classification ──────────────────────
    tier = classify_caption_tier(
        caption_text=caption_payload.get("caption") or "",
        rule_name=caption_payload.get("rule_name") or "",
    )

    # ─── DISTILLED CAPTIONS (flag-gated, default OFF) ────────────
    # Swap the caption TEXT with the validated distilled-template render when one is
    # available + engine-verified; all other surfaces (visual/teaching_meta/etc.) stay
    # exactly as the pipeline produced them. Abstain (None) -> keep existing caption.
    # Validated 91% coverage / 99% truth (backend/scripts/validate_everymove.py).
    if _DISTILLED_CAPTIONS_ENABLED:
        try:
            from services.distilled_caption_service import try_distilled_caption as _tdc
            # Coherence: when this move is the one the previous card told them to
            # play, the generic lessons must not scold it. Mohit 2026-09-13
            # (game c7f3400f m11/m12): the coach said "Play b4", the player played
            # b4 -- the engine's best move -- and the next card replied "that can be
            # okay, but first get your other pieces out".
            _tdc_inputs = inputs
            if (
                inputs.mover_is_user
                and state.last_recommended_san
                and _normalize_san_for_match(inputs.played_san)
                == _normalize_san_for_match(state.last_recommended_san)
            ):
                import dataclasses as _dcs
                _tdc_inputs = _dcs.replace(inputs, move_was_our_recommendation=True)
            _dc = _tdc(_tdc_inputs)
            # ── The words answer to the same verdict as the picture. ───────
            #
            # Mohit, 2026-10-07: "worry about the foundation, the logic, the
            # core that keeps it working perfectly."
            #
            # These templates are fixed sentences that ASSERT material moved.
            # They cannot describe a trade honestly, so they may only speak
            # when the verdict says material actually moved, and in the
            # direction they claim.
            #
            # `one_move_blunder` already carried a guard: abstain unless the
            # opponent's reply wins the piece outright. It measures ONE move
            # from the board after ours, and on move 10 of 043d6b9c Qxd2 really
            # does win a knight there with no recapture -- gain 300 against a
            # threshold of 240, so it fired. What it cannot see is that our
            # knight reached d2 by taking a knight: the exchange began a move
            # earlier and the sequence is even. The card then read "you simply
            # lose it for nothing" about a knight traded for a knight, and
            # closed by telling the player to "count the trade first".
            #
            # The verdict already walks the whole line, so it is the thing to
            # ask. Same blind spot, same answer as the arrows got.
            _CLAIMS_WE_LOSE = ("one_move_blunder", "walked_into_tactic")
            _CLAIMS_WE_MISSED = ("missed_free_material",)
            if _dc and _dc[0]:
                _label = str(_dc[1] or "").split(":")[-1]
                if _label in _CLAIMS_WE_LOSE and _story != "punishment":
                    _dc = None
                elif _label in _CLAIMS_WE_MISSED and _story != "opportunity":
                    _dc = None
                elif ("the line costs you material" in _dc[0]
                      and " loses to " in (caption_payload.get("caption") or "")):
                    _dc = None           # the caption in hand names the line
            # A capture is read as a capture first: "Pins the pawn on f2" was
            # all the card said about a bishop that had just taken a rook.
            _lined_up = (_dc and "x" in (inputs.played_san or "")
                         and str(_dc[1] or "").startswith("facts:")
                         and (caption_payload.get("rule_name") or "") == "R03_aligned_pieces")
            # "Rxc5+ takes your pawn, but your king can take back" hid the whole
            # point: the rook skewers the king and the rook behind it.
            if _lined_up and str(_dc[1]).endswith("sacrifice"):
                _dc = None
            _safe_there = False
            if _lined_up and _dc:
                import chess as _ch
                _bd = _ch.Board(inputs.fen_before)
                _cm = _bd.push_san(inputs.played_san)
                _safe_there = not any(m.to_square == _cm.to_square for m in _bd.legal_moves)
            if _safe_there:
                _line = (caption_payload.get("caption") or "").partition(". ")[2]
                if _line.startswith(("Pins ", "Skewers ", "Lines up ")):
                    # the lesson at the end gives way to what the board shows
                    _dc = (_dc[0].rpartition(". ")[0] + ". It also "
                           + _line[0].lower() + _line[1:], _dc[1])
            if _dc and not _lined_up and not _distilled_may_replace(
                    caption_payload.get("caption") or "", _dc[0] or "",
                    inputs.played_san or ""):
                _dc = None
            if _dc and _dc[0]:
                caption_payload["caption"] = _dc[0]
                caption_payload["rule_name"] = _dc[1]
        except Exception:
            pass

    # Preserve the verified board explanation before any player-memory
    # framing.  Stage 4 keeps these as separate typed fields even when the
    # visible renderer joins them into one natural coaching paragraph.
    #
    # The unearned-verdict softener (v142) used to run only at the composition
    # boundary further down, which left two holes. The board explanation was
    # snapshotted here, BEFORE softening, so the two surfaces disagreed -- the
    # caption said "f3 is playable" while the explanation still said "f3 is a
    # mistake" -- and the explanation is exactly what the caption falls back to
    # when the personalized text fails verification, so a failure shipped the
    # verdict the softener had just refused. Worse, the personalized path
    # composes its caption FROM this snapshot, and the composed text is long
    # enough that the softener's template-shape guard then declines to touch
    # it: prefixing a sentence about the player made an unearned verdict
    # permanent. Soften once, here, before anything is built on top of it.
    caption_payload["caption"] = _soften_verdict_without_evidence(
        _repair_dash_before_sentence((caption_payload.get("caption") or "").strip()),
        mover_is_user=bool(inputs.mover_is_user),
        cp_loss=inputs.cp_loss or 0,
    )
    _board_explanation = (caption_payload.get("caption") or "").strip()
    _player_connection = ""
    _personal_evidence = None
    _rendered_personalization = False

    # ─── 12.5 COACH CONDUCTOR — the player-model thread ──────────
    # docs/pwc_coach_conductor_scope.md. When the player's motif digest is present
    # and THIS user move is an engine-confirmed instance of one of their recurring
    # patterns (walked-into fork / missed-or-found pin·skewer), surface the
    # personalized STATEMENT thread as the caption — the conductor's chosen "one
    # most useful thing". All gating (relevance, restraint, win eval-gain, engine-
    # truth) lives in coach_conductor; here we let it override + stamp the marker.
    _conductor_thread = None
    if inputs.mover_is_user and (
        inputs.player_motif_threads
        or inputs.player_opening_threads
        or inputs.player_concept_threads
        or inputs.strong_openings
    ):
        try:
            if inputs.player_motif_threads:
                from services.coach_conductor import compute_motif_thread
                _conductor_thread = compute_motif_thread(
                    fen_before=inputs.fen_before,
                    played_san=inputs.played_san,
                    best_move_san=inputs.best_move_san,
                    pv_after_played=inputs.pv_after_played,
                    pv_after_best=inputs.pv_after_best,
                    cp_loss=int(inputs.cp_loss or 0),
                    is_user_move=True,
                    threads=inputs.player_motif_threads,
                    threads_pulled=state.conductor_threads_pulled,
                    eval_before_cp=inputs.eval_before_cp,
                    eval_after_cp=inputs.eval_after_cp,
                    mover_is_white=inputs.mover_is_white,
                )
            # Concept memory — user_concept_understanding weaknesses (2026-07-08,
            # docs/pwc_memory_wiring_scope.md §5 Item B). Fires when the played
            # move's principle_id_used matches a weakness concept in the digest.
            # Priority sits between motif (specific pattern) and endgame
            # (position-type): concept is more general than motif but more
            # user-personal than endgame technique.
            if _conductor_thread is None and inputs.player_concept_threads:
                from services.coach_conductor import compute_concept_thread
                _conductor_thread = compute_concept_thread(
                    principle_id_used=caption_facts.get("principle_id_used"),
                    principles_violated=caption_facts.get("caption_facts_principles_violated"),
                    severity=caption_facts.get("severity_practical") or caption_facts.get("severity"),
                    played_san=inputs.played_san,
                    is_user_move=True,
                    threads=inputs.player_concept_threads,
                    threads_pulled=state.conductor_threads_pulled,
                )
            # Endgame technique recognition — a position-based STATEMENT, only when
            # no motif thread already won. Technique-verified by the concept detectors.
            if _conductor_thread is None:
                from services.coach_conductor import compute_endgame_thread
                _conductor_thread = compute_endgame_thread(
                    fen_before=inputs.fen_before,
                    played_san=inputs.played_san,
                    user_is_white=inputs.mover_is_white,
                    threads_pulled=state.conductor_threads_pulled,
                )
            # Opening recurrence — the player's recurring, engine-confirmed opening
            # mistake. PREPENDS its "again" framing to the move's caption so the
            # engine-grounded why + better move survive. Only when no motif/endgame
            # thread already won.
            if _conductor_thread is None and inputs.player_opening_threads:
                from services.coach_conductor import compute_opening_thread
                _conductor_thread = compute_opening_thread(
                    move_history_san=inputs.move_history_san,
                    played_san=inputs.played_san,
                    best_move_san=inputs.best_move_san,
                    practical_tier=caption_facts.get("severity_practical"),
                    user_is_white=inputs.mover_is_white,
                    threads=inputs.player_opening_threads,
                    threads_pulled=state.conductor_threads_pulled,
                )
            # Opening STRENGTH — the mirror of the mistake thread (Item E,
            # docs/pwc_memory_wiring_scope.md). Fires when the user plays a
            # sound move in an opening they own (≥5 games, ≥55% win rate).
            # Same threads_pulled key as the mistake thread so mutually
            # exclusive within a game — a player who's ALSO recurring-
            # mistake-prone in that opening gets the mistake thread first;
            # a player playing cleanly gets the strength callback.
            if _conductor_thread is None and inputs.strong_openings:
                from services.coach_conductor import compute_opening_strength_thread
                _conductor_thread = compute_opening_strength_thread(
                    move_history_san=inputs.move_history_san,
                    played_san=inputs.played_san,
                    practical_tier=caption_facts.get("severity_practical"),
                    user_is_white=inputs.mover_is_white,
                    strong_openings=inputs.strong_openings,
                    threads_pulled=state.conductor_threads_pulled,
                )
            # Identity lead-in (Item C, docs/pwc_memory_wiring_scope.md).
            # Decorate the first-fired conductor thread of the session with a
            # short identity-cued phrase if the fired kind aligns with the
            # user's known main_leak or phase vulnerability. Silent otherwise,
            # once-per-session restraint.
            if _conductor_thread and inputs.player_identity:
                try:
                    from services.coach_conductor import maybe_prepend_identity_lead_in
                    _conductor_thread = maybe_prepend_identity_lead_in(
                        _conductor_thread,
                        inputs.player_identity,
                        state.conductor_threads_pulled,
                    )
                except Exception as _il_exc:
                    logger.info(f"[conductor] identity lead-in skipped: {_il_exc}")
            # Goal anchor (Phase 1 goal-filter, 2026-07-08). When the fired
            # thread's kind aligns with today's session focus topic, append a
            # short anchor line so the goal card and the coaching voice read
            # as one connected thing. Once per session.
            if _conductor_thread and inputs.session_focus:
                try:
                    from services.coach_conductor import maybe_apply_goal_anchor
                    _conductor_thread = maybe_apply_goal_anchor(
                        _conductor_thread,
                        inputs.session_focus,
                        state.conductor_threads_pulled,
                    )
                except Exception as _ga_exc:
                    logger.info(f"[conductor] goal anchor skipped: {_ga_exc}")

            if _conductor_thread and _conductor_thread.get("text"):
                _thread_text = (_conductor_thread.get("text") or "").strip()
                _thread_side = _conductor_thread.get("side")
                if _thread_side in {"offense", "defense", "concept", "opening"}:
                    _player_connection = _thread_text
                    _personal_evidence = {
                        "eligible": True,
                        "source": (
                            "strong_openings"
                            if _conductor_thread.get("kind") == "opening_strength"
                            else {
                                "offense": "player_motif_threads",
                                "defense": "player_motif_threads",
                                "concept": "player_concept_threads",
                                "opening": "player_opening_threads",
                            }.get(_thread_side)
                        ),
                        "kind": _conductor_thread.get("kind"),
                        "key": _conductor_thread.get("motif"),
                    }

                if _CAUSAL_PERSONAL_CAPTIONS_ENABLED:
                    # Personal memory is context, never a substitute for the
                    # move-specific chess reason.  If there is no board
                    # explanation, keep the visible output honest and silent.
                    if _board_explanation:
                        caption_payload["caption"] = (
                            _thread_text + " " + _board_explanation
                        ).strip()
                        _rendered_personalization = bool(_player_connection)
                    else:
                        caption_payload["caption"] = ""
                    caption_payload["rule_name"] = "R_CONDUCTOR_stage4"
                elif inputs.player_context_shadow_only:
                    # Measure eligibility and retain the structured evidence,
                    # without changing the user-visible caption.
                    pass
                elif _conductor_thread.get("prepend"):
                    # Keep the underlying engine why + better move; lead with the
                    # recurrence. If the move had no caption (shouldn't for a real
                    # mistake), at least name the engine's better move so the
                    # "why" law isn't violated.
                    _existing = (caption_payload.get("caption") or "").strip()
                    if _existing:
                        caption_payload["caption"] = _conductor_thread["text"] + " " + _existing
                    else:
                        _b = inputs.best_move_san
                        caption_payload["caption"] = _conductor_thread["text"] + (
                            f" {inputs.played_san} — {_b} was the stronger move." if _b
                            else f" {inputs.played_san} slips here.")
                else:
                    caption_payload["caption"] = _conductor_thread["text"]
                if not _CAUSAL_PERSONAL_CAPTIONS_ENABLED and not inputs.player_context_shadow_only:
                    caption_payload["rule_name"] = "R_CONDUCTOR_thread"
        except Exception as _ct_exc:
            logger.warning(f"[conductor] thread compute failed m{inputs.full_move_number}: {_ct_exc!r}")

    # Exact WDL truth outranks approximate engine prose, but only for a fully
    # validated result change. It deliberately names no unpromoted technique.
    _exact_transferable_instruction = ""
    if (
        _exact_endgame is not None
        and _exact_endgame_cause is not None
    ):
        (
            _exact_headline,
            _exact_caption,
            _exact_transferable_instruction,
        ) = render_exact_endgame_cause(_exact_endgame_cause)
        caption_payload["caption"] = _exact_caption
        caption_payload["rule_name"] = "R_EXACT_ENDGAME_RESULT"
        caption_payload["arrows"] = []
        caption_payload["highlight_squares"] = []
        caption_facts["exact_endgame_evidence"] = _exact_endgame.contract_dict()
        caption_facts["exact_endgame_headline"] = _exact_headline
        _board_explanation = _exact_caption
        _player_connection = ""
        _personal_evidence = None
        _rendered_personalization = False

    # Stage 4's final truth boundary runs AFTER personalization.  The older
    # boundary above protected the base caption but conductor text was appended
    # later and could bypass it.  If the composed text fails, first retain the
    # already-verified board explanation; only then use the deterministic floor.
    _final_verified = False
    # ONE proof licenses both the sentence and the arrow, so they cannot
    # disagree. Measured over 400 games before shipping: back_rank_exposed is
    # true on 136 of 2,312 mistake cards, and only 3 of those can show a mate.
    # The other 133 are geometrically true and coachingly empty -- the same
    # sentence landed up to six times in one game, and once onto an opening
    # card about the Sicilian and the Caro-Kann. That is the principle bank
    # all over again: text that looks like teaching and is not.
    #
    # A weaker gate was measured and rejected rather than guessed at: "the
    # engine's own line sends a rook or queen to our back rank" fires on 25
    # cards, and the first three inspected were Qxd1, Qxh8+ and Rxd8 -- plain
    # captures that happen to land on the back row, nothing to do with mate.
    #
    # So the gate is the mate itself. Rare is the honest answer here; a motif
    # this scarce is a puzzle problem, not a caption problem.
    _back_rank_proof = (
        back_rank_threat_arrows(board_before, played_move, inputs.pv_after_played)
        if caption_facts.get("back_rank_exposed") else []
    )
    # Declared OUTSIDE the try: the arrows read it ~400 lines down, and a name
    # that only exists on the happy path is a NameError waiting for a bad card
    # -- this file has already lost a whole caption block that way.
    _back_rank_said = False
    # Declared out here for the same reason as the name above, and for the
    # same test: when the stage-4 verifier raises, the except path skips
    # the block that sets this and the arrow code below still reads it.
    # test_final_truth_boundary_fails_closed_when_verifier_raises caught it.
    _opening_named = None
    try:
        from services.narrator_claim_verifier import verify_caption as _stage4_verify
        from services.caption_fallback_tiers import tier23_caption as _stage4_floor
        _stage4_facts = {
            "move_san": inputs.played_san,
            "fen_before": caption_facts.get("fen_before") or inputs.fen_before,
            "fen_after": caption_facts.get("fen_after"),
            "is_user_move": bool(inputs.mover_is_user),
            "moving_piece_color": caption_facts.get("moving_piece_color"),
            "is_checkmate": bool(caption_facts.get("is_checkmate")),
            "cp_loss": abs(int(inputs.cp_loss or 0)),
            "eval_before_cp": inputs.eval_before_cp,
            "eval_after_cp": inputs.eval_after_cp,
            "best_move_san": inputs.best_move_san,
            "pv_after_played": list(inputs.pv_after_played or []),
            "pv_after_best": list(inputs.pv_after_best or []),
            "mate_threat_evidence": caption_facts.get("mate_threat_evidence"),
            "opp_unsafe_recapture_pawn_fork_proof": caption_facts.get(
                "opp_unsafe_recapture_pawn_fork_proof"
            ),
            # A named trap's own line, replayed to checkmate: what a player
            # who falls for it gets, said as the trap, not as the engine's line.
            "trap_line_mate": bool(
                ((trap_record or {}).get("lesson") or {}).get("ends_in_mate")),
        }
        def _verify_final(text: str):
            return _stage4_verify(text, _stage4_facts, strict_v2=True)

        # Repair a dash that introduces a whole sentence before anything is
        # verified or shipped, so every downstream path sees the fixed text.
        _repaired = _repair_dash_before_sentence(
            (caption_payload.get("caption") or "").strip())
        _repaired = _soften_verdict_without_evidence(
            _repaired, mover_is_user=bool(inputs.mover_is_user),
            cp_loss=inputs.cp_loss or 0)
        if _repaired != (caption_payload.get("caption") or "").strip():
            caption_payload["caption"] = _repaired

        _candidate = (caption_payload.get("caption") or "").strip()
        _violations = _verify_final(_candidate) if _candidate else []
        if _violations:
            _base_violations = (
                _verify_final(_board_explanation)
                if _board_explanation else ["missing board explanation"]
            )
            if not _base_violations:
                caption_payload["caption"] = _board_explanation
                caption_payload["rule_name"] = (
                    (caption_payload.get("rule_name") or "") + "→PERSONAL_SOFTENED"
                )
                _rendered_personalization = False
            else:
                # SENTENCE SALVAGE — before falling to the floor.
                #
                # The verifier is a whole-caption gate: one false clause
                # anywhere discards every true clause with it, and the floor it
                # falls to is the hollow comparative ("You played X; Y was
                # stronger — it trades his bishop"). On lichess qBNJQg3g move 16
                # the pipeline had already produced the caption the game needed —
                #
                #   "Qf6 lets Qxc5 win your bishop on c5. Nxd3+ was better — it
                #    attacks the undefended pawn on f2, and your knight ..."
                #
                # — and threw ALL of it away over a `free_when_defended`
                # complaint about the SECOND sentence. The player was left with
                # no idea why their move lost a bishop.
                #
                # Keep the sentences that verify, drop the ones that don't. This
                # can only ever retain board-verified text; it never invents a
                # claim, so it cannot lower truthfulness — every surviving
                # sentence passed the same check the floor passes, and the join
                # is re-verified before shipping.
                # docs/review_truth_layer_scope.md, feedback_coverage_is_first_class
                _salvaged = _salvage_verified_sentences(_candidate, _verify_final)
                if _salvaged:
                    caption_payload["caption"] = _salvaged
                    caption_payload["rule_name"] = (
                        (caption_payload.get("rule_name") or "") + "→SENTENCE_SALVAGED"
                    )
                    _board_explanation = _salvaged
                    _rendered_personalization = False
                else:
                    _safe, _ = _stage4_floor(caption_facts, flagged_mistake=True)
                    if _safe and not _verify_final(_safe):
                        caption_payload["caption"] = _safe
                        caption_payload["rule_name"] = (
                            (caption_payload.get("rule_name") or "") + "→FINAL_VERIFY_SOFTENED"
                        )
                        _board_explanation = _safe
                        _rendered_personalization = False
        # ─── The game was already over ───────────────────────────────
        # Mohit 2026-10-09, on Kxe5 in a rook endgame: "why arrows didn't
        # fire, this is pure tactical mistake". The arrows were the small
        # half. The card read "You played Kxe5; Kc5 was stronger", and asked
        # of the engine at three depths:
        #
        #     depth 16   Kc5  -615    Kxe5  -696
        #     depth 22   Kc5  -628    Kxe5  -942
        #     depth 28   Kxe5 -931    Kc5 -7608
        #
        # At depth 28 the ranking inverts: the move the card scolds is the
        # best one, and the move it recommends collapses. White is -6 to -9
        # throughout, so every move loses and "cp_loss 100" is the distance
        # between two lost positions -- exactly where a shallow search is
        # least stable and most confident.
        #
        # Measured over 100 games, 1,056 flagged moves with mate rows already
        # excluded: 133 (12.6%) stand in a position already lost by six pawns
        # or more, and all four rows in the corpus where the PLAYED move IS
        # the engine's best move yet carries a non-zero cp_loss are inside
        # that band (-5.7, -6.7, -5.8, +13.3).
        #
        # DECIDED means decided EITHER WAY -- abs(), so it fires when the
        # player is six pawns up as well as six down. Two of the four
        # self-contradiction rows below are winning positions (+6.57, +13.33),
        # and an instruction is no more trustworthy in a won game than a lost
        # one. smartchesscoach-24 flagged that the prose said "lost by" while
        # the code did not.
        #
        # The number is set by where the engine stops agreeing with itself,
        # not by eye. The four rows are at -5.78, -6.74, +6.57 and +13.33, so
        # 5.5 pawns is the smallest gate that covers all of them; 6.0, which
        # was my first guess, misses one of the four AND misses the card that
        # started this by sixteen centipawns. Cost: 175 of 1,056 flagged
        # moves (16.6%) rather than 133 (12.6%).
        #
        # Three pawns would cut 42% and a three-pawn deficit is still a game.
        # There is no cliff in the curve, so the self-contradiction rows are
        # the only objective evidence available for where to put it.
        #
        # The card is NOT removed -- what goes is the instruction. His own
        # ruling, recorded in R12_blunder.json when the engine-meta clauses
        # were dropped: "stop pretending every move deserves a concrete
        # caption. silence is NOT always worse. silence is better than fake
        # explanation." And it does not say "you were already losing", which
        # he has ruled out separately (feedback_caption_tone_undramatic).
        # ─── SAY WHAT WAS BETTER (backstop) ─────────────────────────
        # Measured 2026-10-10 over Mohit's own stored reviews: 2,081 of 6,815
        # of his flagged cards (31%) hold a best_move_san and never mention
        # it. The board-state producers are the worst -- R16_board_state_
        # fallback omits on 89% of its 1,160 cards, facts:capture_free on 96%
        # of 156 -- and they are the RICHEST captions, not the poorest: HIGH
        # tier is 53% of the omitting cards against 28% of the naming ones.
        #
        # So it is not a plumbing fault. Three plumbing hypotheses were
        # measured against the naming cards as a control and all three died:
        # the stage-4 verdict distribution is the same either way (81% vs 80%
        # absent), pv_after_best is present on 77% of the omitting cards, and
        # the best-move arrow is missing on 88% of BOTH groups. What the
        # describe-only templates lack is a better-move step at all -- they
        # write the whole caption, say what the board looks like, and stop.
        #
        # The worst of them do not merely omit. "Nxa5 wins the pawn for
        # nothing -- nothing of theirs guards it" was served on a 77cp mistake
        # where the engine wanted Be3: the card PRAISES the move it flags.
        #
        # Stage 11c above DECORATES an existing "{best} was better" clause
        # with its why, so it cannot help a caption that never wrote the
        # clause. This writes it.
        #
        # WHY IT SITS HERE, below the verifier, and not up beside 11c:
        # best_move_why is not always true. The first version appended it
        # blind and let the whole-caption gate judge; over 60 games 3 of 38
        # residual cards lost the clause, and the verifier was right --
        # "Ne4 was better - it opens the line, and your queen can then play
        # Qh4+" on a KNIGHT move, and "Kd4 was better - 3 opponent pieces are
        # aimed at your king on c5" where the post-move board has none. Down
        # here _verify_final is in scope, so the sentence is checked on its
        # own and a failing why falls back to a form that states no board
        # fact and therefore cannot be false. The recommendation survives
        # even when its reason does not.
        #
        # Ordering: before the decided-position gate directly below, so a
        # position the result has already left strips the instruction straight
        # back out; and before the opening decorator, which needs a named
        # better move to anchor its lesson to.
        #
        # The cp gate is the canonical mistake bar, not the 50cp flag: Mohit
        # 2026-10-10 on a 51cp card, "this is actually not a bad move, right
        # we should stop flagging 51cp as inaccuracy". Below 100 the gentler
        # "{best} was a bit stronger" in caption_fallback_tiers owns
        # the band and this must not talk over it.
        try:
            _sb_cap = (caption_payload.get("caption") or "").strip()
            _sb_best = (inputs.best_move_san or "").strip()
            _sb_why = (caption_facts.get("best_move_why") or "").strip()
            # The mover's OWN loss, so an opponent card is measured by
            # how bad the opponent's move was rather than by a field
            # that is always 0 for them.
            _sb_cp = abs(int(
                (inputs.cp_loss if inputs.mover_is_user
                 else inputs.opp_cp_loss) or 0))
            # 100 is the canonical mistake bar for OUR moves -- Mohit on
            # a 51cp card: "this is actually not a bad move, right we
            # should stop flagging 51cp as inaccuracy". On an OPPONENT
            # card the caption has already said "is an inaccuracy" out
            # loud, so naming what they should have played completes the
            # sentence rather than escalating it. The band below 100 was
            # supposed to belong to _better_suffix, but that only runs
            # inside tier23_caption and these cards never reach it, so
            # nobody owned it: 2,934 of 2,936 opponent inaccuracy cards
            # (99.9%) named no better move at all.
            _sb_floor = 100 if inputs.mover_is_user else 50
            if (_sb_cap and _sb_best
                    and _sb_cp >= _sb_floor
                    and _sb_best != (inputs.played_san or "")
                    and _sb_best not in _sb_cap
                    and not caption_facts.get("is_checkmate")):
                from services.caption_config import MAX_CAPTION_WORDS as _SB_CAP
                _sb_join = " " if _sb_cap.endswith((".", "!", "?")) else ". "
                def _sb_fits(_s, _base=_sb_cap, _cap=_SB_CAP):
                    return len((_base + " " + _s).split()) <= _cap
                _sb_add = _sb_mark = ""
                # Voice follows the mover. "{best} was better" addressed
                # to the reader is wrong under a card badged Opponent --
                # the same bug class as the hardcoded "You played Be7"
                # on an opponent card, flagged live on eb189840 move 12.
                _sb_you = bool(inputs.mover_is_user)
                if _sb_why:
                    _sb_try = (
                        f"{_sb_best} was better — it {_sb_why}."
                        if _sb_you else
                        f"They missed {_sb_best} — it {_sb_why}.")
                    if _sb_fits(_sb_try) and not _verify_final(_sb_try):
                        _sb_add, _sb_mark = _sb_try, "→SAY_BETTER_WHY"
                if not _sb_add:
                    # No why, or a why the board does not support. Naming the
                    # move alone is incomplete and he has said so -- it
                    # "raises the student's why? and walks away" -- but it
                    # asserts nothing about the position, so it cannot be
                    # wrong, and it still beats a card that describes a
                    # mistake approvingly. Marked so the two forms stay
                    # countable rather than blurring into one number.
                    _sb_bare = (f"{_sb_best} was better here." if _sb_you
                                else f"They missed {_sb_best} here.")
                    _sb_add, _sb_mark = (
                        (_sb_bare, "→SAY_BETTER_BARE") if _sb_fits(_sb_bare)
                        else ("", "→SAY_BETTER_TOO_LONG"))
                _sb_full = _sb_cap + _sb_join + _sb_add if _sb_add else ""
                if _sb_full and not _verify_final(_sb_full):
                    caption_payload["caption"] = _sb_full
                    caption_payload["rule_name"] = (
                        (caption_payload.get("rule_name") or "") + _sb_mark)
                    _board_explanation = _sb_full
                elif not _sb_add:
                    # Nothing shipped, and the rule name says so. A skip that
                    # leaves no trace is a skip nobody can count, and an
                    # unmeasured skip is how a gate drifts.
                    caption_payload["rule_name"] = (
                        (caption_payload.get("rule_name") or "") + _sb_mark)
        except Exception as _sb_exc:
            logger.warning(
                f"[say_better] backstop failed m{inputs.full_move_number}: {_sb_exc!r}")

        # ── What the move let them do (2026-10-13) ──────────────────
        # Mohit: "why can't we build it deterministically, we already
        # have all the chess facts and stockfish there". This is that:
        # the opponent's first reply in each stored line, differenced,
        # with the difference read off the board.
        #
        # Skipped when the card already explains the played move, so it
        # cannot double up on "Nxe4 leaves the knight on e4 hanging" or
        # on a punishment clause that already names the same reply.
        try:
            _rg = caption_facts.get("reply_gap") or {}
            # The material sentence stands only on a mistake or worse; the
            # card's own rating-aware tier decides (see reply_gap_sentence).
            # The tier is this function's `practical`, not a field of
            # MoveInputs: the first version of this line read
            # inputs.severity_practical, which does not exist, so the tier
            # was always None and the ledger sentence shipped on no card at
            # all (347-game dry run, 2026-11-06: 309 old sentences removed,
            # 0 ledger sentences in their place).
            _rg_sev = (getattr(practical, "practical_tier", None)
                       or caption_facts.get("severity_practical"))
            _rg_cap = (caption_payload.get("caption") or "").strip()
            # The sentence is about the PLAYED move. When the card already
            # named the better move, "That" would bind to it: name the
            # played move instead.
            _rg_best = (inputs.best_move_san or "").rstrip("+#")
            _rg_subject = None
            if _rg_best and _re_pb.search(
                    r"(?<![A-Za-z0-9])" + _re_pb.escape(_rg_best)
                    + r"(?![A-Za-z0-9])", _rg_cap):
                _rg_subject = (inputs.played_san or "").strip() or None
            _rg_line = reply_gap_sentence(
                _rg, mover_is_user=bool(inputs.mover_is_user),
                severity=_rg_sev, subject=_rg_subject)
            _rg_reply = (_rg.get("their_reply") or "").strip()
            # The square matters as much as the move. Measured on real
            # cards: "Qd7 ... you moved your queen away from defending
            # e5" then "That lets them take the pawn on e5", and
            # "Bxf7+ ... opponent recaptures on f7" then "That lets
            # them take the bishop on f7". Both name the square, not
            # the reply, so a SAN-only check let the duplicate through.
            _rg_sq = (_rg.get("capture_square") or "").strip()
            _already = (
                not _rg_line
                or not _rg_cap
                or "lets you play" in _rg_cap
                or "lets them" in _rg_cap
                or (_rg_reply and _rg_reply in _rg_cap)
                or (_rg_sq and _re_pb.search(
                    r"(?<![A-Za-z0-9])" + _re_pb.escape(_rg_sq)
                    + r"(?![A-Za-z0-9])", _rg_cap)))
            if not _already:
                from services.caption_config import (
                    MAX_CAPTION_WORDS as _RG_CAP,
                )
                # Check and material together do not always fit under the
                # cap. The material sentence carries the loss, so it is
                # tried on its own before the check is.
                _rg_candidates = [_rg_line]
                _rg_allows = list(_rg.get("allows") or [])
                if len(_rg_allows) > 1:
                    for _rg_one in ("material", "check"):
                        if _rg_one in _rg_allows:
                            _rg_candidates.append(reply_gap_sentence(
                                dict(_rg, allows=[_rg_one]),
                                mover_is_user=bool(inputs.mover_is_user),
                                severity=_rg_sev, subject=_rg_subject))
                _rg_join = " " if _rg_cap.endswith((".", "!", "?")) else ". "
                _rg_shipped = False
                for _rg_try in _rg_candidates:
                    if not (_rg_try or "").strip():
                        continue
                    # A card that ends on its lesson keeps that ending: the
                    # sentence goes in front of it, not after it ("After
                    # Na3, Bxa3 simply takes your knight." belongs before
                    # "When something of yours is attacked, look for your
                    # own attack before you move it."; 2026-11-12).
                    _rg_sents = [x for x in _re_pb.split(
                        r"(?<=[.!?])\s+", _rg_cap) if x.strip()]
                    if len(_rg_sents) > 1 and _ends_with_lesson(_rg_cap):
                        _rg_full = " ".join(
                            _rg_sents[:-1] + [_rg_try.strip(), _rg_sents[-1]])
                    else:
                        _rg_full = _rg_cap + _rg_join + _rg_try.strip()
                    if (len(_rg_full.split()) <= _RG_CAP
                            and not _verify_final(_rg_full)):
                        caption_payload["caption"] = _rg_full
                        caption_payload["rule_name"] = (
                            (caption_payload.get("rule_name") or "")
                            + "→REPLY_GAP")
                        _board_explanation = _rg_full
                        _rg_shipped = True
                        break
                if not _rg_shipped:
                    # A sentence existed and nothing shipped: the cap or the
                    # final verifier stopped every candidate. Marked, so the
                    # gate can be counted instead of drifting unseen.
                    caption_payload["rule_name"] = (
                        (caption_payload.get("rule_name") or "")
                        + "→GAP_SENTENCE_VETOED")
        except Exception as _rg_exc:
            logger.warning(
                f"[reply_gap] m{inputs.full_move_number}: {_rg_exc!r}")

        # ── The count on a weak pawn ────────────────────────────────
        # Mohit, on a card reading "Qc1 was better - it attacks the pawn
        # on e3, which only their queen defends": it should teach the
        # plan of adding an attacker, "that's a good teaching on
        # attacking weak pieces".
        #
        # Gated hard. The underlying fact is true on 57% of flagged
        # cards, and a sentence at that rate is wallpaper
        # ([[feedback_principle_bank_is_filler]]):
        #   - the caption must ALREADY name that square, so the count
        #     completes a claim the card is making instead of attaching
        #     to an incidental target
        #   - PAWN targets only: every other piece answers an extra
        #     attacker by moving, so the rule would simply be false
        #   - at least one real defender: 1v0 is a hanging pawn
        # 1.87% of flagged cards survive all three.
        try:
            _ct = caption_facts.get("contested_target") or {}
            _ct_sq = _ct.get("square") or ""
            _ct_cap = (caption_payload.get("caption") or "").strip()
            # The caption must ALREADY name that square, so the count
            # completes a claim the card is making instead of attaching
            # to an incidental target.
            #
            # As a STANDALONE token: a plain substring test matches "f2"
            # inside "Rxf2", the played move's own SAN, which is how the
            # sentence first shipped onto a card that never discussed
            # f2 at all.
            _ct_named = bool(_ct_sq) and bool(_re_pb.search(
                r"(?<![A-Za-z0-9])" + _re_pb.escape(_ct_sq) + r"(?![A-Za-z0-9])",
                _ct_cap))
            if (_ct_named and inputs.mover_is_user  # "You attack" is about the student
                    and not caption_facts.get("is_checkmate")):
                # Short on purpose. The word cap cuts at the LAST
                # sentence boundary, so a long append is the first thing
                # deleted -- the e3 card renders at 56 of 60 words with
                # the original wording, one clause from silently losing
                # the whole lesson. Both forms still end on the rule.
                _ct_add = weak_pawn_count_sentence(_ct)
                if _ct_add:
                    from services.caption_config import (
                        MAX_CAPTION_WORDS as _CT_CAP,
                    )
                    _ct_full = (
                        _ct_cap
                        + (" " if _ct_cap.endswith((".", "!", "?")) else ". ")
                        + _ct_add)
                    # the word cap cuts at the LAST sentence boundary, so
                    # an over-long append would delete itself
                    if (len(_ct_full.split()) <= _CT_CAP
                            and not _verify_final(_ct_full)):
                        caption_payload["caption"] = _ct_full
                        caption_payload["rule_name"] = (
                            (caption_payload.get("rule_name") or "")
                            + "→PAWN_COUNT")
                        _board_explanation = _ct_full
        except Exception as _ct_exc:
            logger.warning(
                f"[pawn_count] m{inputs.full_move_number}: {_ct_exc!r}")

        _DECIDED_CP = 550
        try:
            _eval_before = inputs.eval_before_cp
            # A lost position does not, by itself, disqualify a move from
            # being explained. The gate exists to stop us REACHING for a
            # lesson when the engine contradicts itself in a decided
            # position -- not to suppress one the engine has already given.
            #
            # Measured over 2,347 of Mohit's cards: of 309 silenced here, 43
            # had a punishment verdict and 52 an opportunity -- 95 cards,
            # 31%, where Stockfish's own line explains the move and we said
            # nothing because the eval was past 5.5 pawns. A player at -7.0
            # who then hangs a rook has still hung a rook.
            #
            # So the gate now fires only on `neither`, which is precisely the
            # set where there is no engine-backed story and anything we add
            # would be us inventing one.
            # SAFEGUARD: the classification alone does not earn the bypass.
            # A verdict is only allowed to override the gate when there is an
            # actual engine continuation behind it -- otherwise a classifier
            # bug would let an unsupported explanation through precisely where
            # the gate exists to stop one. The verdict must be backed by the
            # line it claims to come from: a punishment by the line after the
            # played move, an opportunity by the line after the engine's.
            _verdict_backed = (
                (_story == "punishment" and bool(inputs.pv_after_played))
                or (_story == "opportunity" and bool(inputs.pv_after_best))
            )
            _already_decided = (
                _eval_before is not None
                and abs(int(_eval_before)) >= _DECIDED_CP
                and int(inputs.cp_loss or 0) > 0
                and not caption_facts.get("is_checkmate")
                and not _verdict_backed
            )
        except (TypeError, ValueError):
            _already_decided = False
        if _already_decided and caption_payload.get("caption"):
            _best = inputs.best_move_san
            # When the move played IS the best move the cut below blanks
            # the card, and on purpose: those are the self-contradicting
            # rows this gate was built for, where the grade can call the
            # best move "a small mistake" (R159 count: 539 such cards).
            # The one sentence spared is the trade offer -- "Qc8 offers a
            # queen trade: if Qxc8+, Kxc8 takes back." is board fact, true
            # whatever the grade says, and it was never an instruction.
            _trade_offer_of_best = (
                _best == inputs.played_san
                and (caption_payload.get("rule_name") or "").startswith(
                    "R_TIER3_trade_offer"))
            if (_best and not _trade_offer_of_best
                    and _best in (caption_payload.get("caption") or "")):
                _stripped = _drop_the_better_move_clause(
                    caption_payload["caption"], _best)
                # Empty is a legitimate outcome, not a failure to strip. On
                # the card that prompted this the instruction IS the sentence
                # -- "You played Kxe5; Kc5 was stronger" is one clause -- so
                # removing the claim removes the card, and that is correct.
                # His ruling when the engine-meta clauses were dropped:
                # "silence is NOT always worse. silence is better than fake
                # explanation."
                # What survives the strip has to still SAY something about
                # this position. Mohit, reading his own cards 2026-10-12, hit
                # "Look at what is already aimed at your king before you
                # move." and "Those pieces did not arrive by accident..." --
                # generic principles left standing after the instruction was
                # removed, with the arrow gone too. That is not silence, it is
                # filler wearing silence's clothes, and it is worse than the
                # card that was there before this gate existed.
                #
                # A square reference is the cheapest proof that a sentence is
                # about THIS board rather than any board. No square, no card.
                if _stripped != caption_payload["caption"]:
                    _keeps_board = bool(
                        _re_pb.search(r"\b[a-h][1-8]\b", _stripped or ""))
                    if _stripped and not _keeps_board:
                        _stripped = ""
                    caption_payload["caption"] = _stripped
                    caption_payload["rule_name"] = (
                        (caption_payload.get("rule_name") or "")
                        + ("→DECIDED" if _stripped else "→DECIDED_SILENT")
                    )
                    _board_explanation = _stripped

        # ─── Name the opening, where the lesson is an opening lesson ──
        # Mohit 2026-10-10 on 2...Bg4 in a Philidor, badged inaccuracy at
        # 51cp with no reason: "it should be captioned in as an opening
        # teaching... which opening, what's better in this opening".
        #
        # It DECORATES: the opening leads and the caption follows intact.
        # Writing a competing sentence was measured first and dropped -- it
        # named the opening and deleted the reason, which is a bad trade.
        # Runs after the decided-position gate on purpose: if that stripped
        # the instruction there is no better move left to anchor to, and
        # name_the_opening declines on its own.
        if (inputs.opening_name and caption_payload.get("caption")
                and int(inputs.cp_loss or 0) >= 30):
            try:
                from services.opening_lessons import name_the_opening
                _opening_named = name_the_opening(
                    caption_payload["caption"], inputs.fen_before,
                    inputs.full_move_number, inputs.best_move_san,
                    inputs.opening_name)
            except Exception:
                _opening_named = None
            if _opening_named is not None:
                caption_payload["caption"] = _opening_named.caption
                caption_payload["rule_name"] = (
                    (caption_payload.get("rule_name") or "") + "→OPENING")
                if _board_explanation:
                    _board_explanation = _opening_named.caption

        # A stalemate ends the game as a draw, and 127 of the 132 corpus
        # cards where a winning player stalemated never said so. One read
        # "Your opponent tidys up the king, keeping it safe" on the move that
        # turned a lost game into a draw.
        #
        # It lives here, not in a rule file, because it is a property of the
        # board after the move rather than of any rule: those 132 come from 16
        # different rules, and 64 are opponent moves carrying a stored cp_loss
        # of 0 that every severity gate routes to the praise tiers. Patching
        # one rule file moves 27 of 132.
        #
        # Leading matters twice: it is the headline, and the word cap cuts from
        # the end, so what gets dropped is the less important half. Placed
        # above the final verify so the result passes the same check as every
        # other caption. docs/stalemate_scope.md
        if caption_facts.get("played_is_stalemate"):
            caption_payload["caption"] = _lead_with_the_stalemate(
                caption_payload.get("caption") or "",
                played_san=inputs.played_san,
                mover_is_user=bool(inputs.mover_is_user),
                threw_away_win=bool(
                    caption_facts.get("played_stalemate_threw_away_win")
                ),
                best_move_san=inputs.best_move_san,
            )
            caption_payload["rule_name"] = (
                (caption_payload.get("rule_name") or "") + "→STALEMATE_LEAD"
            )
            _board_explanation = caption_payload["caption"]

        # The back-rank warning rides ALONG with the material reason, never
        # instead of it. Mohit 2026-10-06: "this is backrank mate but doesn't
        # show in caption or arrows". His card already said he drops a rook,
        # which is true and is not the bigger danger: the king on g8 has f7, g7
        # and h7 all filled by its OWN pawns, so a rook reaching the back row
        # mates. Appended rather than substituted because losing the rook is
        # still the first thing he needs to know.
        #
        # Not phrased as a mate claim: on that card Black holds with Be6 or
        # Qf6, so the sentence says the king has no way out, which is true of
        # the position whatever they choose.
        #
        # v198 ran this append ~400 lines further down, AFTER TextSurface had
        # already copied caption_payload["caption"] into the decision. The
        # sentence rendered correctly and was written into a dict nothing read
        # again, so not one card ever carried it -- Mohit 2026-10-07: "you
        # said, this was fixed, but not". It now sits where the stalemate
        # lead-in sits, above the final verify, so the joined caption passes
        # the same check as every other caption; a join that fails the check
        # is dropped rather than dragging a verified card down with it.
        # ...unless the mate rule is already teaching this exact lesson. On
        # 3664ffcd m14 the card read "Your own pawns sealed the first rank and
        # left your king nowhere to go -- that is a back-rank mate", and the
        # append said it a second time in different words. The test is
        # structural, not a search for words: R01_mate picks its variant from
        # services/mate_lesson, the same module /admin/detector-review asks, so
        # asking it here cannot drift from what the card actually said. That
        # card already draws the mating move too, so suppressing both surfaces
        # loses nothing.
        _mate_rule_owns_it = False
        if (caption_payload.get("rule_name") or "").startswith("R01_mate"):
            try:
                from services.mate_lesson import lesson_from_caption_facts
                _mate_rule_owns_it = lesson_from_caption_facts({
                    "fen_before": inputs.fen_before,
                    "played_san": inputs.played_san,
                    "pv_after_played": list(inputs.pv_after_played or []),
                    "mate_info": caption_facts.get("mate_info"),
                }) == "back_rank"
            except Exception:
                _mate_rule_owns_it = False
        # Once per game, on the same restraint the conductor threads use. The
        # mate proof alone does not stop the nag: on 7b966897 the king sat on
        # e1 behind its own pawns for five straight moves, so Qc1# stayed
        # provable and five cards in a row carried the identical sentence. A
        # lesson repeated every move is a scoreboard, not coaching.
        _BACK_RANK_KEY = ("back_rank_warning",)
        _said_already = _BACK_RANK_KEY in state.fired_state_keys
        if (_back_rank_proof and not _mate_rule_owns_it and not _said_already
                and caption_payload.get("caption")):
            try:
                from services.caption_templates import render_template
                _br = render_template(
                    "R12_blunder", "back_rank_no_escape", caption_facts
                )
            except Exception:
                _br = ""
            if _br and _br not in caption_payload["caption"]:
                _joined = caption_payload["caption"].rstrip() + " " + _br
                # Fit inside the word cap, for the same reason the better-move
                # backstop checks it: the final _enforce_word_cap cuts at the
                # last sentence boundary, so the stage that appends LAST is the
                # one it eats. Over the pinned sample this lesson was the text
                # dropped on 3 of 21 truncations, the only 3 that were not
                # opening-course filler. Declining costs the same lesson and
                # does not spend the budget on text nobody reads.
                from services.caption_config import MAX_CAPTION_WORDS as _BR_CAP
                if len(_joined.split()) > _BR_CAP:
                    _joined = ""
                if _joined and not _verify_final(_joined):
                    caption_payload["caption"] = _joined
                    if _board_explanation:
                        _board_explanation = _joined
                    caption_payload["rule_name"] = (
                        (caption_payload.get("rule_name") or "") + "→BACK_RANK"
                    )
                    _back_rank_said = True
                    _fired_state_keys_added.add(_BACK_RANK_KEY)

        # The verdict speaks in the words too, not only in the arrows.
        #
        # An `opportunity` card whose caption never names the move the engine
        # wanted is a card that knows the lesson and withholds it -- and the
        # arrow is then suppressed as well, because the picture may not say
        # what the words do not. 171 of 1,322 opportunity cards were in that
        # state. This leads with the chance, because it IS the lesson, and
        # keeps whatever the card already said after it.
        # Mate outranks material, and the classifier cannot see mate -- it
        # only counts pieces. On one card the played move allowed mate next
        # move and this wanted to open with "You had Bxd5, taking their
        # knight on d5". A knight is not the subject of that card.
        try:
            from services.severity import MATE_SENTINEL_CP as _MATE_CP
        except Exception:
            _MATE_CP = 9000
        _mate_on_the_board = bool(
            caption_facts.get("allows_forced_mate")
            or caption_facts.get("missed_forced_mate_line")
            or (inputs.eval_after_cp is not None
                and abs(int(inputs.eval_after_cp)) >= _MATE_CP)
        )
        # A `neither` card has no material story, and those are the cards
        # that say the least -- "brings the queen to a more active spot" on
        # move 2 Qh4 of a French, which is praise for the thing that is wrong.
        # When the engine's own line walks the piece straight home, that IS
        # the reason, and it is on the board. 17x against its own base rate;
        # the positional detector rejected the day before ran at 1.2x.
        if _story == "neither" and not _mate_on_the_board:
            # CAUSE before SYMPTOM. "The knight comes straight back to b1" is
            # what you watch happen; "the knight blocks its own c-pawn" is why
            # it happens, and only the second one transfers to the next game.
            # Both are true of Mohit's move 6 Nc3 and the card spoke the
            # weaker one. When the cause answers, it leads and the undone
            # narration is dropped rather than appended -- two explanations of
            # one move read as a card that cannot make its mind up.
            _blocked_line = ""
            try:
                from services.contrastive_reasoner import q_blocked_a_plan
                _b_before = chess.Board(inputs.fen_before)
                _b_after = _b_before.copy()
                _b_after.push(_b_before.parse_san(inputs.played_san))
                _blocked_line = _say_the_plan_is_blocked(
                    q_blocked_a_plan({
                        "before": _b_before,
                        "after": _b_after,
                        "played_san": inputs.played_san,
                        "best_san": inputs.best_move_san or "",
                        "pv_best": list(inputs.pv_after_best or ()),
                        "pv_played": list(inputs.pv_after_played or ()),
                    }),
                    bool(inputs.mover_is_user),
                )
            except Exception as _blk_exc:
                logger.warning(
                    f"[blocked_plan] m{inputs.full_move_number}: {_blk_exc!r}")
                _blocked_line = ""

            _undone = move_is_undone(
                inputs.fen_before, inputs.played_san,
                list(inputs.pv_after_played or ()),
            )
            _undone_line = _blocked_line or _say_the_move_is_undone(
                _undone,
                bool(inputs.mover_is_user),
                cheaper_chasers(inputs.fen_before, inputs.played_san)
                if _undone else None,
            )
            if _undone_line:
                # The tail survives only if it names the better move. What is
                # usually there is floor text that PRAISES the move -- "brings
                # the queen to a more active spot" sitting under "the queen has
                # to come straight back". Same rule the stalemate lead uses,
                # and for the same reason: a card may not contradict itself.
                _tail = (caption_payload.get("caption") or "").strip()
                if _tail and not _names_the_move(_tail, inputs.best_move_san):
                    _tail = ""
                caption_payload["caption"] = (
                    f"{_undone_line} {_tail}" if _tail else _undone_line
                )
                caption_payload["rule_name"] = (
                    (caption_payload.get("rule_name") or "")
                    + ("→PLAN_BLOCKED" if _blocked_line else "→MOVE_UNDONE")
                )
                _board_explanation = caption_payload["caption"]

        if _story == "opportunity" and not _mate_on_the_board:
            _missed_line = _say_the_missed_chance(
                board_before,
                (_story_detail or {}).get("missed_move"),
                bool(inputs.mover_is_user),
                caption_payload.get("caption"),
            )
            if _missed_line:
                _tail = (caption_payload.get("caption") or "").strip()
                caption_payload["caption"] = (
                    f"{_missed_line} {_tail}" if _tail else _missed_line
                )
                caption_payload["rule_name"] = (
                    (caption_payload.get("rule_name") or "") + "\u2192MISSED_CHANCE_SAID"
                )
                _board_explanation = caption_payload["caption"]

        _final_text = (caption_payload.get("caption") or "").strip()
        _final_verified = bool(
            _final_text and not _verify_final(_final_text)
        )
    except Exception as _stage4_exc:
        logger.warning(
            f"[stage4_final_verify] m{inputs.full_move_number}: {_stage4_exc!r}"
        )
        # The truth boundary is unavailable, so no chess claim may ship.  Empty
        # text is intentional: callers can render their non-claim UI state, but
        # they cannot mistake an unchecked sentence for verified coaching.
        caption_payload["caption"] = ""
        caption_payload["rule_name"] = (
            (caption_payload.get("rule_name") or "") + "→FINAL_VERIFY_SILENT"
        )
        _board_explanation = ""
        _rendered_personalization = False

    # Caption classification must describe the final text, not the pre-
    # personalization template selected earlier.
    tier = classify_caption_tier(
        caption_text=caption_payload.get("caption") or "",
        rule_name=caption_payload.get("rule_name") or "",
    )

    _provenance = [caption_payload.get("rule_name") or "R_FALLBACK"]
    if _exact_endgame_cause is not None:
        _provenance.append(
            f"exact_endgame:{_exact_endgame_cause.evidence_fingerprint}"
        )
    _primary_reason = caption_facts.get("primary_reason") or {}
    if isinstance(_primary_reason, dict) and _primary_reason.get("category"):
        _provenance.append(f"reason:{_primary_reason['category']}")
    if _conductor_thread:
        _provenance.append(
            f"player_context:{_conductor_thread.get('side')}:{_conductor_thread.get('kind')}"
        )

    # Transfer the lesson without inventing a new knowledge catalog.  Prefer
    # the exact principle cue selected earlier.  A fired tactical thread may
    # reuse the matching cue from the canonical principle catalog.  Otherwise
    # a strict best-move purpose fact can become a position-specific next-game
    # scan.  If none of those facts exists, stay empty and honest.
    _transferable_instruction = (
        _exact_transferable_instruction
        or caption_facts.get("principle_cue")
        or ""
    )
    if not _transferable_instruction and _conductor_thread:
        _motif_principle = {
            "fork": "TAC_FORK_PATTERN",
            "pin": "TAC_PIN_PATTERN",
            "skewer": "TAC_SKEWER_PATTERN",
            "discovered_attack": "TAC_DISCOVERED_PATTERN",
            "loose_piece": "TAC_HANGING_PIECE",
        }.get(_conductor_thread.get("motif"))
        _entry = _PRINCIPLES_BY_ID.get(_motif_principle, {}) if _motif_principle else {}
        _transferable_instruction = (
            _entry.get("cue_top_n") or _entry.get("cue_absent") or ""
        )
    if not _transferable_instruction and inputs.mover_is_user and int(inputs.cp_loss or 0) >= 30:
        _best_purpose = (caption_facts.get("best_move_why") or "").strip().rstrip(".")
        if _best_purpose:
            _transferable_instruction = (
                f"Next time, before you commit, look for a move that {_best_purpose}."
            )

    explanation = CaptionExplanation(
        board_explanation=_board_explanation,
        player_connection=_player_connection,
        transferable_instruction=_transferable_instruction,
        confidence=(
            "verified" if _final_verified
            else "limited" if (caption_payload.get("caption") or "").strip()
            else "silent"
        ),
        provenance=_provenance,
        personal_evidence=_personal_evidence,
        final_verified=_final_verified,
        rendered_personalization=_rendered_personalization,
        rollout_mode=("visible" if _CAUSAL_PERSONAL_CAPTIONS_ENABLED else "shadow"),
    )

    # ─── Build the decision ──────────────────────────────────────
    # The word cap is enforced HERE, where the caption is finalised, and not
    # only at stage 9. Measured over 3,755 user cards at 50cp+: 18 captions
    # exceeded the 60-word cap with no change of mine and 19 with the
    # better-move backstop, so the stage-9 _enforce_word_cap call is not
    # constraining the final text -- R12_blunder alone ships 9 over-cap
    # captions with no later appender involved. Everything between stage 9 and
    # this line appends: the pin context, the opening decorator, the stalemate
    # lead, the back-rank warning, move-undone, the backstop. Only the backstop
    # checked the cap, and even it was defeated -- on Qf6 in 9b845c4c it left
    # the caption at exactly 60 words and BACK_RANK then added 21 more.
    #
    # Six guards and a seventh for the next appender is the wrong shape. This
    # is the one place every caption passes through, which is why a sentence
    # appended BELOW this line never reaches a card -- a bug this file has
    # already had, with the back-rank warning, earlier the same day.
    #
    # _enforce_word_cap cuts at the last sentence boundary inside the window
    # and logs what it dropped, so no text disappears silently.
    # The engine's own first choice is never "a small mistake" (R152: 16 cards).
    # The cost came from two separate searches.
    if inputs.best_move_san and inputs.played_san == inputs.best_move_san:
        caption_payload["caption"] = best_move_is_no_mistake(
            caption_payload.get("caption"), inputs.played_san)
    # The note was the card's only words, and it was about another move.
    if (caption_facts.get("curriculum_note_left_out") and inputs.mover_is_user
            and inputs.best_move_san and inputs.best_move_san != inputs.played_san
            and not (caption_payload.get("caption") or "").strip()):
        caption_payload["caption"] = (
            f"You played {inputs.played_san}; {inputs.best_move_san} was stronger.")
    _final_caption = caption_payload.get("caption") or ""
    if _final_caption:
        try:
            from services.caption_renderer import _enforce_word_cap as _cap_fn
            _final_caption = _cap_fn(
                _final_caption, caption_payload.get("rule_name") or "")
        except Exception as _cap_exc:
            logger.warning(
                f"[word_cap] final enforcement failed "
                f"m{inputs.full_move_number}: {_cap_exc!r}")
    text = TextSurface(
        caption=_final_caption,
        rule_name=caption_payload.get("rule_name") or "R_FALLBACK",
    )
    # V5 move_output reads from caption_payload (renderer output),
    # NOT caption_facts. Match that source for zero-diff parity.
    # Mohit 2026-09-17: "our geometry the way it shows is terrible, it kills
    # the experience -- remove that, don't delete the code, just stop showing
    # geometry." The trap picture draws up to _CAP = 14 arrows on one board,
    # which reads as clutter rather than a lesson. Every arrow the review card
    # renders passes through here, so this is the one place to hold them back.
    #
    # Nothing is deleted: the builders still run and still populate
    # caption_payload, so the facts, the cap and the dedupe are all intact and
    # REVIEW_LEGACY_ARROWS=true restores the old picture unchanged. Arrows that
    # are themselves the lesson opt back in by carrying "teach": True, so a
    # focused two-or-three arrow picture can ship without reopening the flood.
    _arrows_out = list(caption_payload.get("arrows") or [])
    # The one picture that earns its place on the board today: a check that
    # also piles a second attacker onto a piece. Tagged "teach" so it survives
    # the suppression below.
    # ...but only when it is true of the board the card is SHOWING. The review
    # board renders fen_after -- board_before plus the move that was PLAYED --
    # while this picture is computed on board_before plus the BEST move. Those
    # are the same position only when the player found the best move.
    #
    # Measured over 500 games: of 514 cards drawing this picture, 276 (54%)
    # drew it for a position the card never displays. The other two teach-arrow
    # builders (the trap cage and the punishment arrows) both compute on
    # board_before + played_move, so they were aligned all along; this one was
    # the odd source out.
    #
    # Reported 2026-09-22, on an opponent card: "Opponent's b4 is a major
    # blunder. Play Qe7 -- it attacks the queen on h7", with the arrow drawn
    # at White's queen on h7. best_move_uci there is the OPPONENT's best
    # alternative, a move the caption never mentions and the board never
    # reaches -- and "Qe7" happened to be legal for both sides, so the two
    # readings of three characters looked like one.
    # The engine's continuation after its own best move. v181 made this the
    # source of the check-picture's TARGET, so both callers below need it: one
    # draws the picture on the board the player reached, the other relocates it
    # onto the board the best move would have reached.
    _engine_line = list(inputs.pv_after_best or ())
    if not _engine_line and inputs.best_move_san == inputs.played_san:
        # They played the best move, so the line after it IS the best line.
        _engine_line = list(inputs.pv_after_played or ())

    # Declared before the branch because the floor at the bottom reads them on
    # every path. The file has already lost a whole caption block to a name
    # that only existed on one arm and a NameError swallowed by a bare except.
    _reply_san = None
    _after_opp_board = None
    _caption_is_about_reply = False
    _arrows_caption_text = None

    if inputs.mover_is_user:
        _played_uci = played_move.uci() if played_move else ""
        # The move WE missed, drawn on our own cards too.
        #
        # Mohit 2026-10-07, on move 13 c5 of 043d6b9c, reading the engine-paths
        # panel: "verdict is opportunity, but no arrows." The verdict was right
        # and nothing acted on it, because _missed_move_arrow was only ever
        # wired on the opponent branch. His rule is "any side (me or
        # opponent)", and this was only one side.
        _user_after_board = None
        if _story == "opportunity":
            try:
                _user_after_board = board_before.copy()
                _user_after_board.push(played_move)
            except Exception:
                _user_after_board = None
        _teach_arrows = (
            _missed_move_arrow(
                board_before, _user_after_board, caption_facts,
                caption_payload.get("caption"),
            )
            if _user_after_board is not None else []
        )
        if not _teach_arrows:
            _teach_arrows = (
                _check_attack_arrows(board_before, inputs.best_move_uci, _engine_line)
                if _played_uci and _played_uci == (inputs.best_move_uci or "")
                else []
            )
    else:
        # Their move is on the board; what the card recommends is our reply.
        # When the payoff is delayed, the sequence picture explains more than
        # the single-move one -- it is the difference between "here is what
        # the knight attacks" and "here is why the rook gets the bishop".
        # The choice lives in opponent_reply_picture so framework.decide can
        # make it again once the stored caption has replaced these words.
        _arrows_caption_text = str(caption_payload.get("caption") or "")
        _opp_pic = opponent_reply_picture(
            board_before, played_move,
            caption_text=_arrows_caption_text,
            caption_facts=caption_facts, story=_story,
            pv_after_played=inputs.pv_after_played,
        )
        _after_opp_board = _opp_pic["after_board"]
        _reply_san = _opp_pic["reply_san"]
        _caption_is_about_reply = _opp_pic["about_reply"]
        _teach_arrows = _opp_pic["arrows"]
    # One picture per card. The check picture is rarer and more striking, so it
    # wins when both are available; otherwise show what the blunder gave away.
    # Their reply AND the piece it costs, in that order -- the two halves of
    # one sentence, not a choice between them.
    #
    # v187 made this an either/or and Mohit caught it immediately: "now, it
    # removed the arrow of g7 to g6 attacking the queen, the idea is to show
    # player why this move is bad when he played Qh5, as he didn't see g6, you
    # know while already knight is under attack, so 2 attacks and one is gone
    # now". He is right, and the chain only reads with both: g6 blocks the
    # check and hits the queen, so the queen has to move, so the knight it was
    # defending falls. Drawing only the knight loses the cause; drawing only
    # g6 was the v186 picture that never mentioned the knight.
    # The sequence picture, for OUR mistakes too.
    #
    # Mohit 2026-10-07, on move 17 of 043d6b9c ("Be6 loses to Bxh7+", drawn as
    # a lone d3->h7): "i want arrow to show up complete posisoin and i don't
    # undresatnd why arrow missed this one... it just showed the first Bxh7+,
    # why it stopped building further arrows?"
    #
    # Because _punishment_arrows returns after the first move when that move
    # is a capture, and Bxh7+ is a capture. It was built to stop the picture
    # CONTRADICTING the sentence, and it does that well; it was never built to
    # tell a story. _line_sequence_arrows was, and it already knows this exact
    # shape -- the sacrifice branch inside it carries Mohit's 2026-10-02 and
    # 2026-10-06 notes -- but it was only ever wired on opponent cards.
    #
    # Same gate as _punishment_arrows (our move, real loss) so this cannot
    # start drawing on quiet moves. It self-limits: it returns nothing unless
    # our payoff is at least the third step, which is precisely the case the
    # single-move builders cannot draw.
    # ...and only when there is a punishment to show. This is the user-side
    # twin of the opponent gate: a `neither` card has no material story and an
    # `opportunity` card is about the move NOT played, so neither earns a
    # five-move plan of what happens next.
    if (not _teach_arrows and inputs.mover_is_user
            and (inputs.cp_loss or 0) >= 100 and _story == "punishment"):
        _seq_board = None
        try:
            _seq_board = board_before.copy()
            _seq_board.push(played_move)
        except Exception:
            _seq_board = None
        if _seq_board is not None:
            # The board handed in is AFTER our own move, so the side to move
            # in it is the opponent and this whole line is theirs, not ours.
            # Without line_is_ours=False the builder paints their winning
            # capture in our own "your payoff" green -- see its docstring.
            _teach_arrows = _line_sequence_arrows(
                _seq_board, list(inputs.pv_after_played or ()),
                line_is_ours=False,
            )

    # Only a punishment card draws a punishment. On Nxd2 -- knight traded for
    # knight, no material story -- this drew a red arrow for Qxd2, which is a
    # recapture, not a refutation.
    if not _teach_arrows and _story == "punishment":
        _punish = _punishment_arrows(
            board_before,
            played_move,
            mover_is_user=inputs.mover_is_user,
            cp_loss=inputs.cp_loss,
            # A real parameter, never read off `inputs` inside the builder:
            # the narration block lost a whole section to exactly that slip.
            pv_after_played=list(inputs.pv_after_played or ()),
        )
        _victim = _abandoned_defender_arrows(
            board_before,
            played_move,
            mover_is_user=inputs.mover_is_user,
            cp_loss=inputs.cp_loss,
            pv_after_played=list(inputs.pv_after_played or ()),
        )
        # Four is the ceiling the other builders already observe, and the
        # punishment half comes first because it is the move they play next.
        _seen_pairs = set()
        _teach_arrows = []
        for _a in list(_punish) + list(_victim):
            _key = (_a["from"], _a["to"])
            if _key in _seen_pairs:
                continue
            _seen_pairs.add(_key)
            _teach_arrows.append(_a)
            if len(_teach_arrows) >= 4:
                break
    # THE FLOOR: a card that names a move always draws that move.
    #
    # Mohit 2026-10-18, asked whether the recommended move should draw its own
    # blue arrow when nothing else is drawable: "yes, it should always draw
    # it's own blue arrow".
    #
    # This was already the written intent on the `neither` branch above --
    # "The recommended move is drawn, because the caption names it, and
    # nothing more is claimed" -- and the code did not deliver it, because
    # _reply_attack_arrows emits the blue move arrow only ALONGSIDE a target,
    # a check or a winning capture. So a card reading "Play Qd3" with nothing
    # concrete to threaten rendered over a bare board. v222 made that visible
    # on 42 more cards by dropping the false payoff arrows that were carrying
    # the blue one.
    #
    # It goes here, last, rather than inside _reply_attack_arrows: two
    # fallbacks above are gated on `not _teach_arrows`, so a builder that
    # always returns something would shadow the five-move plan and the
    # punishment picture with a single arrow. Every richer builder has already
    # declined by this line.
    #
    # The arrow cannot be false. It points at the move the sentence just told
    # them to play, on the board that sentence is about, and it is drawn only
    # after the move is confirmed legal there -- no claim about what it wins.
    if not _teach_arrows and _caption_is_about_reply:
        _teach_arrows = _named_move_arrow(_after_opp_board, _reply_san)

    if _teach_arrows:
        # On a collision the TAGGED copy wins. The old order kept the untagged
        # one, which the suppression filter below then stripped -- so a picture
        # another rule had already drawn came out as no arrows at all.
        #
        # Qd5+ forking the rook on a8 and the king on g8 rendered with an empty
        # board: the fork rule emitted d5->a8 and d5->g8 untagged, the dedupe
        # dropped the tagged duplicates as "already there", and the filter then
        # removed the originals for having no tag.
        _teach_pairs = {(a["from"], a["to"]) for a in _teach_arrows}
        _arrows_out = _teach_arrows + [
            a for a in _arrows_out
            if (a.get("from"), a.get("to")) not in _teach_pairs
        ]
    if os.environ.get("REVIEW_LEGACY_ARROWS", "false").strip().lower() != "true":
        _arrows_out = [a for a in _arrows_out if a.get("teach") is True]
    # Mohit asked for exactly this picture (fb_1c52480b2e9b, v166): "it should
    # draw a line from Qa5 to [the] bishop and our bishop to [the] bishop and a
    # queen checking the king, so it's easy." It is real teaching -- it was
    # just being drawn over the position the player actually reached, where
    # those pieces are somewhere else. So it ships on its own board instead of
    # being dropped.
    _best_arrows: List[Dict[str, str]] = []
    _best_arrows_fen = ""
    # Declared outside the branch on purpose: it is read again further down to
    # decide whether the shape arrows are suppressed, and the branch does not
    # always run. A name that only exists on some paths is how this file lost a
    # whole caption block to a NameError swallowed by a bare except.
    _mate_picture: List[Dict[str, str]] = []
    if not inputs.mover_is_user or (played_move and played_move.uci() != (inputs.best_move_uci or "")):
        # When the recommended move is MATE, show the mate rather than the
        # attack. Mohit: "this is a proper mating pattern... this is a geometry
        # to learn and remember". _check_attack_arrows draws what the move
        # attacks, which on a mate is the king and nothing else; the lesson is
        # which squares the king cannot use and who covers them.
        _mate_picture = _mate_geometry_arrows(
            board_before, inputs.best_move_uci
        )
        # Order matters: mate first, then the whole winning plan, then the
        # single-move pictures. Mohit 2026-10-06: "i want to show the complete
        # idea with arrow... so user can see everything together". A lone
        # arrow onto a piece that then runs away teaches a 1000-rated player
        # nothing; the chase is the lesson.
        # Order matters, and v166's picture keeps its place. _check_attack_arrows
        # is the one Mohit asked for in fb_1c52480b2e9b and three tests pin its
        # exact output; the plan and the bare move are what fill the silence
        # BELOW it, not replacements for it.
        _candidate = (
            _mate_picture
            or _check_attack_arrows(
                board_before, inputs.best_move_uci, _engine_line
            )
            or winning_plan_arrows(
                board_before, inputs.best_move_uci, inputs.pv_after_best
            )
            or recommended_move_arrows(
                board_before, inputs.best_move_uci, inputs.pv_after_best
            )
        )
        if _candidate:
            try:
                _bb = board_before.copy()
                _bb.push(chess.Move.from_uci(str(inputs.best_move_uci)))
                _best_arrows = _candidate
                _best_arrows_fen = _bb.fen()
            except Exception:
                _best_arrows = []
                _best_arrows_fen = ""
    # When the lesson is a missed mate, the mate picture is the only picture.
    #
    # Mohit 2026-10-06, after the badge and caption were both fixed: "now shows
    # missed mate, but arrows are still showing for missed skewer". He was
    # looking at a card that said "Bd5 missed a checkmate" over an alignment
    # picture -- e8->d8, d8->c7, d5->a8 -- drawn by a shape detector that had
    # fired independently. Three surfaces, two of them now agreeing and the
    # loudest one still telling the old story.
    #
    # The mate geometry cannot simply be moved onto this board: it lives on the
    # position AFTER the mating move, which is why it carries its own FEN. On
    # the board the player is looking at, their bishop has already left e6, so
    # e6->d7 is not a line that exists. So the shape arrows go rather than get
    # replaced -- silence beats contradiction, the same rule the reply-arrow
    # builder follows -- and the mate picture stays on the surface whose board
    # it is true of.
    if not shape_arrows_survive_mate_picture(_mate_picture, _best_arrows):
        _arrows_out = mate_arrows_for_played_board(
            board_before, played_move, inputs.best_move_uci
        )
    # A card that names a better move and draws nothing is the complaint that
    # keeps coming back -- "no arrow here, why the hell", "now why not arrow
    # here?". The recommended move is legal on the board before the played
    # move, and that board shares its coordinates with the one on screen, so
    # the instruction can always be drawn even when no threat picture fires.
    # The whole plan goes on the board the player is looking at.
    #
    # v166 kept the recommended move's consequences off this board because
    # drawing them here was "real teaching drawn over the wrong position". That
    # rule was written against arrows that CONTRADICT what is on screen -- an
    # arrow starting where a piece no longer stands, describing a line that is
    # blocked right now.
    #
    # Mohit 2026-10-06 drew the distinction the rule was missing: "it's not
    # wrong teaching, it's what was missed from the player and it's what makes
    # him see things". A plan he did not play is not a false claim about the
    # position; it is the lesson, and the caption beside it already says
    # "Be5 was better". Putting it one click away under "What if I played X?"
    # defeats the point of showing it -- he asked to "see everything together".
    #
    # So the contract changes deliberately, with its tests, rather than being
    # broken by accident: this board may carry the plan for the move we are
    # recommending. What has NOT changed is that every arrow must be a move the
    # engine's own line actually plays, drawn in the coordinates of the
    # position before the played move.
    # ...but only when the caption actually NAMES the move being drawn.
    #
    # Mohit 2026-10-07, on move 3 of 413fcce2 -- he played Bc4, graded good at
    # 5cp, and the card drew f1->b5: "why arrow shows up here?" The words were
    # "Italian Game. The bishop on c4 eyes f7, the weakest square in Black's
    # camp." Nothing on that card mentions Bb5. The reasoning above assumes
    # "the caption beside it already says 'Be5 was better'", and on a good-move
    # card it says no such thing -- so the picture showed one move while the
    # sentence taught another.
    #
    # Two routes get here with no better-move sentence: a good move keeps its
    # engine best_move_uci (Bb5 over Bc4) even at 5cp, and the distilled
    # opening captions swap the TEXT only, by design, leaving whatever arrows
    # the pipeline had already built. Measured over 463 stored user cards that
    # draw ONLY the best move: 187 (40.4%) never name it, and 182 of those 187
    # are moves graded good.
    #
    # This is the same fault the opponent path fixed on 2026-09-28 with the
    # same test, arriving by a third route, so it gets the same answer rather
    # than a new one.
    _best_move_is_named = _names_the_move(
        str(caption_payload.get("caption") or ""), inputs.best_move_san
    )
    # ...and never on a card with no material story at all. That is the Nc4
    # card: five arrows of a queen walking through empty squares, under the
    # words "Nc4 doesn't change much here".
    if (not _arrows_out and inputs.mover_is_user and inputs.best_move_uci
            and _best_move_is_named and _story != "neither"):
        # A SACRIFICE never passes the winning-plan test, because the whole
        # point is that material comes out level or worse while the initiative
        # does not. Mohit 2026-10-06, on a card whose engine move was Bxf2+:
        # "this is a sacrifice, so it should show the complete line why a
        # sacrifice is better here".
        #
        # On rnbq1rk1/ppp2ppp/3p1n2/2b1p1N1/2B1P3/P1N5/1PPP1PPP/R1BQK2R b the
        # line is Bxf2+ Kxf2 Ng4+ Kg1 Qxg5: give the bishop, the king MUST
        # take, the knight comes with check, the queen collects the knight on
        # g5. Net is +90 -- pawn and knight for a bishop -- so the 300cp gate
        # refuses it, correctly and uselessly.
        #
        # _line_sequence_arrows already knows this shape; it was built for the
        # Bxf7+ card in v183 and has a branch for a first capture that LOSES
        # material on its own square. It was only ever wired to opponent cards.
        _sac_line = (
            [inputs.best_move_san] + list(inputs.pv_after_best or ())
            if inputs.best_move_san else []
        )
        _arrows_out = winning_plan_arrows(
            board_before, inputs.best_move_uci, inputs.pv_after_best
        ) or _line_sequence_arrows(board_before, _sac_line) or [
            a for a in recommended_move_arrows(
                board_before, inputs.best_move_uci, inputs.pv_after_best
            )
            if a.get("color") == "blue"
        ]

    # The same warning, drawn. The caption above says the king has no way out;
    # a card that says it and shows nothing is the complaint that keeps coming
    # back. back_rank_threat_arrows draws the mating move itself, on the board
    # the card is showing, and only when the board proves the mate.
    # Gated on the SENTENCE, not on the fact: an arrow the words never explain
    # is the "why this arrow?" complaint, and the caption can still come out
    # empty here -- the final verify silences a card whose truth boundary threw.
    if _back_rank_said:
        _seen_pairs = {(a.get("from"), a.get("to")) for a in _arrows_out}
        for _a in _back_rank_proof:
            if (_a["from"], _a["to"]) not in _seen_pairs:
                _arrows_out = _arrows_out + [_a]
                _seen_pairs.add((_a["from"], _a["to"]))

    # An opening card that names a better move and draws nothing is the
    # complaint that keeps coming back. The recommended move is legal on the
    # board before the played move, which is the frame the card renders, so
    # it can always be drawn -- but only when nothing better is already there.
    if _opening_named is not None and not _arrows_out:
        _arrows_out = list(_opening_named.arrows)

    visual = VisualSurface(
        arrows=_arrows_out,
        arrows_chosen_for=_arrows_caption_text,
        highlight_squares=caption_payload.get("highlight_squares") or [],
        best_move_arrows=_best_arrows,
        best_move_arrows_fen=_best_arrows_fen,
    )
    # Mohit 2026-05-31: extract the severity WORD R12 chose for the
    # rendered caption so downstream surfaces (Lab badge, mastery
    # evidence cards, future home-intel) don't text-parse the caption
    # themselves. R12's severity_phrases are fixed strings; matching
    # them here is reliable. Returns None for non-R12 captions (R15
    # good-move, opening intro, silent) so badge falls back to stored
    # classification.
    _caption_severity_word = _extract_caption_severity_word(
        caption_payload.get("caption") or ""
    )
    teaching_meta = TeachingMeta(
        severity=canonical.user_facing_tier,
        severity_canonical=practical.canonical_tier,
        severity_practical=practical.practical_tier,
        caption_tier=tier,
        caption_severity_word=_caption_severity_word,
        # Built last, from the final rule chain and the final caption, because
        # the splices that speak about the played move run after the renderer.
        explains_played=_what_explains_the_played_move(
            caption_facts,
            caption_payload.get("rule_name"),
            caption_payload.get("caption"),
        ),
        has_teaching_content=(tier == "HIGH"),
        principle_id_used=caption_facts.get("principle_id_used"),
        principle_cue=caption_facts.get("principle_cue") or "",
        shape_pattern_id=(shape_pattern_record or {}).get("pattern_id"),
        shape_pattern_name=(shape_pattern_record or {}).get("pattern_name"),
        shape_pattern_desc=(shape_pattern_record or {}).get("pattern_desc"),
        shape_pattern_targets=(shape_pattern_record or {}).get("targets") or [],
        shape_pattern_mover=(shape_pattern_record or {}).get("mover"),
        shape_pattern_executing_move=(shape_pattern_record or {}).get("executing_move"),
        mover_winprob_before=practical.mover_winprob_before,
        mover_winprob_after=practical.mover_winprob_after,
        mover_winprob_delta=practical.winprob_delta,
        mover_state_before=practical.state_before,
        mover_state_after=practical.state_after,
        stayed_winning=practical.stayed_winning,
        decisiveness_changed=practical.decisiveness_changed,
    )
    if _CAUSAL_PERSONAL_CAPTIONS_ENABLED and explanation.transferable_instruction:
        # Existing Review UI already has a distinct habit-cue surface.  Feed
        # it from the typed Stage 4 decision only after rollout is enabled;
        # shadow generation remains invisible.
        teaching_meta.principle_cue = explanation.transferable_instruction
    state_mutations = StateMutations(
        fired_principles_added=_fired_principles_added,
        fired_state_keys_added=_fired_state_keys_added,
        active_trap_after=new_active_trap,
        active_trap_cleared=(state.active_trap is not None and new_active_trap is None),
        active_trap_step_cursor_after=new_step_cursor,
        active_trap_setup_completed_by_user_after=new_setup_completed,
        prev_user_eval_after=(inputs.eval_after_cp if inputs.mover_is_user else state.prev_user_eval_after),
        # Remember what we just told them to play. Set on an opponent card
        # ("Play b4 ..."); only ever read by the very next move.
        last_recommended_san_after=(
            caption_facts.get("user_best_reply_san")
            if not inputs.mover_is_user else None
        ),
        conductor_threads_pulled_added=(
            {f"{_conductor_thread['side']}:{_conductor_thread['motif']}"}
            if _conductor_thread else set()
        ),
    )

    # ─── 13. R17 coach-move narration (PWC only — populated when
    # coach_move_context was passed; returns None otherwise so the
    # MoveTeachingDecision.coach_extras field stays None for V5 review
    # and PWC user-side moves). Per [[one-source-of-truth-for-coaching]]
    # this is the central-layer replacement for smart_coaching.py.
    coach_extras = populate_coach_extras(caption_facts)

    # ─── 14. R18 socratic user-mistake narration (PWC only — populated
    # when socratic_context was passed AND inject_socratic_user_facts
    # didn't suppress via cp_loss/threat/opening gates). Per
    # [[one-source-of-truth-for-coaching]] this is the central-layer
    # replacement for smart_coaching.generate_smart_user_feedback.
    socratic_extras = populate_socratic_extras(caption_facts)

    legal_material_loss_cause = None
    if inputs.mover_is_user and inputs.best_move_san:
        # Already built above, before the caption was written, so the rules
        # could see a forced mate. Reused here rather than replayed twice.
        # build_legal_material_loss_cause answers a board question -- "after
        # this move, is something of mine worth >=150cp capturable for free?"
        # -- and this path used the answer as a verdict on the move, with no
        # other test at all. See the two gates below; both were chosen from
        # the measured distribution of 641 cards over 500 analysed games, not
        # from taste. Cross-tab (cost of the move x how decided the game
        # already was, eval units normalised):
        #
        #   cp_loss     close   one better   decided 600+   over 1500+   row
        #     <30           5           14             23            7    49
        #     <50           0            7              3            4    14
        #     <75           3           12             16            2    33
        #    <100           2           15             16            0    33
        #    <150          10           23             23            5    61
        #    <300           8           53             65            0   126
        #   >=300          47          159             77           42   325
        _board_cause_allowed = (
            int(inputs.cp_loss or 0) >= LEGAL_LOSS_MIN_COST_CP
            and not _position_already_decided(inputs.eval_after_cp)
        )
        board_cause = (
            build_legal_material_loss_cause(
                fen_before=inputs.fen_before,
                played_san=inputs.played_san,
                best_move_san=inputs.best_move_san,
                minimum_gain_cp=REVIEW_LEGAL_LOSS_FLOOR_CP,
            )
            if _board_cause_allowed
            else None
        )
        if (
            exact_line_cause is not None
            and exact_line_cause.lesson_kind
            in {"missed_forced_mate", "allowed_forced_mate"}
        ):
            legal_material_loss_cause = exact_line_cause
        else:
            legal_material_loss_cause = board_cause or exact_line_cause

    selected_cause = _exact_endgame_cause or legal_material_loss_cause
    candidate_comparison = build_candidate_comparison(inputs, selected_cause)

    return MoveTeachingDecision(
        text=text,
        visual=visual,
        teaching_meta=teaching_meta,
        state_mutations=state_mutations,
        debug_facts=caption_facts,
        trap_record=trap_record,
        shape_pattern_record=shape_pattern_record,
        should_skip=False,
        skip_reason="",
        coach_extras=coach_extras,
        coach_line_moves=_coach_line_moves,
        coach_line_length_hint=_coach_line_length_hint,
        socratic_extras=socratic_extras,
        explanation=explanation,
        cause=selected_cause,
        conductor_thread=_conductor_thread,
        exact_endgame_evidence=(
            _exact_endgame.contract_dict() if _exact_endgame is not None else None
        ),
        human_policy_evidence=inputs.human_policy_evidence,
        candidate_comparison=candidate_comparison,
    )


# ──────────────────────────────────────────────────────────────────────
# Practice recall lines (docs/objective_practice_connection_scope.md)
#
# When the coach opens the board at a moment from the student's own game it
# has to say WHICH moment, and that sentence is chess-teaching prose about a
# real position. It therefore belongs here, inside the central layer, and
# goes through the same board verifier as every other caption rather than
# being hand-assembled at the call site. The guard that flagged the first
# version (backend/scripts/check_caption_sources.py) was right.
# ──────────────────────────────────────────────────────────────────────

# Said when the facts do not support a specific sentence. It makes no claim
# about the board at all, so there is nothing in it to be wrong.
PRACTICE_RECALL_NEUTRAL = "This position came up in one of your own games."


def _practice_recall_facts(observation: Mapping[str, Any]) -> Dict[str, Any]:
    """The evidence packet the verifier needs, from one stored observation."""
    import chess as _chess

    fen_before = observation.get("fen_before")
    fen_after = None
    try:
        board = _chess.Board(str(fen_before or ""))
        uci = str(observation.get("move_uci") or "")
        if uci:
            board.push(_chess.Move.from_uci(uci.lower()))
            fen_after = board.fen()
    except (ValueError, AssertionError, _chess.InvalidMoveError,
            _chess.IllegalMoveError):
        fen_after = None
    return {
        "move_san": observation.get("move_san"),
        "fen_before": fen_before,
        "fen_after": fen_after,
        "is_user_move": True,
        "cp_loss": abs(int(observation.get("cp_loss") or 0)),
        "eval_before_cp": observation.get("eval_before"),
        "eval_after_cp": observation.get("eval_after"),
        "best_move_san": None,
        "pv_after_played": [],
        "pv_after_best": [],
    }


def _practice_recall_candidate(objective_key: str,
                               observation: Mapping[str, Any]) -> Optional[str]:
    played = observation.get("move_san")
    if not played:
        return None

    if objective_key == "piece_safety":
        fact = observation.get("destination_safety_exact") or {}
        piece = fact.get("moved_piece")
        square = fact.get("destination")
        reply = fact.get("opponent_reply_san")
        if piece and square and reply:
            return (f"You played {played}, putting your {piece} on {square}, "
                    f"and {reply} took it.")
        if reply:
            return f"You played {played} and {reply} took the piece."
        return None

    if objective_key == "missed_tactic":
        # Deliberately says nothing about whether the played move was good.
        # The detector proves another move wins material; it proves nothing
        # about this one, and an earlier wording that said "you played X
        # instead" was false on a position where X took the enemy queen.
        return (f"Here you played {played}. There is a move in this position "
                f"that wins material, and I would like you to find it.")

    return None


def build_practice_recall(objective_key: str,
                          observation: Mapping[str, Any]) -> Dict[str, Any]:
    """One verified sentence naming the moment this practice position is.

    Returns {"text", "verified", "violations"}. When the board verifier
    objects to anything in the sentence, the student gets the neutral line
    instead -- a caption that cannot be checked is not shipped just because
    it reads well.
    """
    candidate = _practice_recall_candidate(str(objective_key or ""), observation)
    if not candidate:
        return {"text": PRACTICE_RECALL_NEUTRAL, "verified": False,
                "violations": [{"check": "no_candidate",
                                "detail": "facts do not support a specific line"}]}
    try:
        from services.narrator_claim_verifier import verify_caption
        violations = verify_caption(candidate,
                                    _practice_recall_facts(observation),
                                    strict_v2=True)
    except Exception as exc:  # pragma: no cover - verifier unavailable
        logger.warning("build_practice_recall: verifier failed (%s)", str(exc)[:120])
        return {"text": PRACTICE_RECALL_NEUTRAL, "verified": False,
                "violations": [{"check": "verifier_error",
                                "detail": type(exc).__name__}]}
    if violations:
        logger.info("build_practice_recall: rejected %r (%s)",
                    candidate[:80], violations)
        return {"text": PRACTICE_RECALL_NEUTRAL, "verified": False,
                "violations": violations}
    return {"text": candidate, "verified": True, "violations": []}


# Appreciation lines. A coach who only ever names faults is not a coach, and
# these are chess prose about a real position, so they are built here and
# board-verified like everything else. Deliberately modest sentences: they
# say what the student DID, not how good it was, because the stored fields
# record a decision, not a judgement of brilliance.
_STRENGTH_LINES = {
    "found_best_in_critical":
        "In that game you found {move} at the moment it mattered.",
    "punished_opponent_blunder":
        "When they slipped, you took your chance with {move}.",
    "responded_to_threat":
        "You saw what they were threatening and answered with {move}.",
    # Never "could not be taken": the detector only judges a square they CAN
    # take on, so that sentence was false every time it was said (tester,
    # 14 Dec: "You put your rook on c7 where it could not be taken", and
    # White's rook took it). Nor "taking it would have cost them" (R79): what
    # "exchange_is_safe" proves is that taking does not WIN them anything --
    # often an even trade (Nc3, Nxc3 bxc3). A capture gets its own line below.
    "kept_piece_safe":
        "You put your {piece} on {square}, where they could not win it.",
}
# kept_piece_safe when the move took something: they can often take back
# (Bxd8 Rxd8), so the proved claim is about the whole exchange.
_SAFE_CAPTURE_LINE = "You took their {taken} with {move}, and taking back does not win them anything."
_PIECE_NAMES = {1: "pawn", 2: "knight", 3: "bishop", 4: "rook", 5: "queen"}


def _safe_square_proof(observation: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The board, read again: the piece can be taken on its square and every
    way of taking it loses them material. A move the engine merely did not
    mind ("move_not_costly") is not keeping a piece safe: that includes a
    piece simply left to be taken."""
    from services.destination_safety_detector import derive_destination_safety_exact

    proof = derive_destination_safety_exact({
        "fen_before": observation.get("fen_before"),
        "move_uci": observation.get("move_uci"),
        "cp_loss": observation.get("cp_loss"),
    })
    if proof.get("outcome") != "handled" or proof.get("reason") != "exchange_is_safe":
        return None
    import chess as _chess

    try:
        board = _chess.Board(str(observation.get("fen_before")))
        move = _chess.Move.from_uci(str(observation.get("move_uci") or "").lower())
    except (ValueError, TypeError):
        return None
    if move not in board.legal_moves:
        return None
    # Which line is chosen by what the move did, never by its wording.
    if board.is_capture(move):
        taken = (_chess.PAWN if board.is_en_passant(move)
                 else (board.piece_type_at(move.to_square) or 0))
        if not _PIECE_NAMES.get(taken) or (proof.get("net_material_loss_cp") or 0) > 0:
            return None
        return dict(proof, captured=_PIECE_NAMES[taken])
    # A quiet move: taking it wins them nothing.
    if (proof.get("exact_exchange_gain_cp") or 0) > 0:
        return None
    return dict(proof, captured=None)


def build_strength_note(kind: str,
                        observation: Mapping[str, Any]) -> Dict[str, Any]:
    """One verified sentence appreciating something the student actually did.

    Returns {"text", "verified", "violations"}; an unverifiable sentence is
    not shipped, and the caller shows nothing rather than vague praise.
    Praise with a wrong fact in it is worse than silence.
    """
    template = _STRENGTH_LINES.get(str(kind or ""))
    played = observation.get("move_san")
    taken = None
    if not template or not played:
        return {"text": "", "verified": False,
                "violations": [{"check": "no_candidate", "detail": str(kind)}]}
    fact = observation.get("destination_safety_exact") or {}
    if kind == "kept_piece_safe":
        fact = _safe_square_proof(observation)
        if fact is None:
            return {"text": "", "verified": False,
                    "violations": [{"check": "not_safe_on_board", "detail": str(kind)}]}
        if fact.get("captured"):
            template, taken = _SAFE_CAPTURE_LINE, fact["captured"]
    try:
        candidate = template.format(
            move=played,
            piece=fact.get("moved_piece") or "piece",
            square=fact.get("destination") or "",
            taken=taken or "")
    except (KeyError, IndexError):
        return {"text": "", "verified": False,
                "violations": [{"check": "template_error", "detail": str(kind)}]}
    if "{" in candidate or candidate.rstrip().endswith("on ."):
        return {"text": "", "verified": False,
                "violations": [{"check": "incomplete_facts", "detail": str(kind)}]}
    try:
        from services.narrator_claim_verifier import verify_caption
        violations = verify_caption(candidate,
                                    _practice_recall_facts(observation),
                                    strict_v2=True)
    except Exception as exc:  # pragma: no cover
        logger.warning("build_strength_note: verifier failed (%s)", str(exc)[:120])
        return {"text": "", "verified": False,
                "violations": [{"check": "verifier_error",
                                "detail": type(exc).__name__}]}
    if violations:
        return {"text": "", "verified": False, "violations": violations}
    return {"text": candidate, "verified": True, "violations": []}


# ---------------------------------------------------------------------------
# in-game coaching moments (Play With Coach)
#
# The same rule as the practice recall above: the logic lives in the coaching
# module, every sentence about the board is assembled HERE and verified before
# it can reach a student. A sentence that will not verify is not softened and
# not silenced -- it falls back to a line that makes no board claim.
# ---------------------------------------------------------------------------
IN_GAME_NEUTRAL_ASK = ("Hold on a second -- what were you looking at when you "
                       "chose that move?")
IN_GAME_NEUTRAL_NOTE = "Let's keep going."


def _in_game_facts(fen_before: str, move_san: str, move_uci: str,
                   cp_loss: Any = None,
                   best_move_san: Optional[str] = None) -> Dict[str, Any]:
    """The evidence packet the verifier needs, from the live move."""
    import chess as _chess

    fen_after = None
    try:
        board = _chess.Board(str(fen_before or ""))
        if move_uci:
            board.push(_chess.Move.from_uci(str(move_uci).lower()))
            fen_after = board.fen()
    except (ValueError, AssertionError, _chess.InvalidMoveError,
            _chess.IllegalMoveError):
        fen_after = None
    try:
        loss = abs(int(cp_loss or 0))
    except (TypeError, ValueError):
        loss = 0
    return {
        "move_san": move_san,
        "fen_before": fen_before,
        "fen_after": fen_after,
        "is_user_move": True,
        "cp_loss": loss,
        "eval_before_cp": None,
        "eval_after_cp": None,
        "best_move_san": best_move_san,
        "pv_after_played": [],
        "pv_after_best": [],
    }


def _verified(candidate: str, facts: Mapping[str, Any],
              fallback: str) -> Dict[str, Any]:
    try:
        from services.narrator_claim_verifier import verify_caption
        violations = verify_caption(candidate, dict(facts), strict_v2=True)
    except Exception as exc:  # pragma: no cover - verifier unavailable
        return {"text": fallback, "verified": False,
                "violations": [{"check": "verifier_error",
                                "detail": f"{type(exc).__name__}: {exc}"[:160]}]}
    if violations:
        return {"text": fallback, "verified": False, "violations": violations}
    return {"text": candidate, "verified": True, "violations": []}


def build_missed_chance_ask(fen_before: str, move_san: str, move_uci: str,
                            cp_loss: Any = None) -> Dict[str, Any]:
    """The coach stops the student on the objective's own moment.

    It names NO square and NO move: the whole point is that the student is
    asked what they were looking at before anything is given away.
    """
    candidate = (f"Hold on a second. There was something to win in this "
                 f"position and {move_san} let it go. Before I show you -- "
                 f"what were you looking at when you played it?")
    facts = _in_game_facts(fen_before, move_san, move_uci, cp_loss)
    return _verified(candidate, facts, IN_GAME_NEUTRAL_ASK)


def build_missed_chance_reveal(fen_before: str, move_san: str, move_uci: str,
                               winning_san: str,
                               cp_loss: Any = None) -> Dict[str, Any]:
    """What was actually there, once the student has answered."""
    # Says only what the prover proves: that this move wins material. It does
    # NOT say it was the best move -- in the position this was first run on,
    # the engine preferred something else again (Bxf7+ over Nxe4), and "that
    # was the move" would have been a claim nothing here establishes.
    candidate = (f"{winning_san} wins material straight away, and after "
                 f"{move_san} the chance is gone.")
    facts = _in_game_facts(fen_before, move_san, move_uci, cp_loss,
                           best_move_san=winning_san)
    return _verified(candidate, facts, IN_GAME_NEUTRAL_NOTE)


def build_chance_taken_note(fen_before: str, move_san: str,
                            move_uci: str) -> Dict[str, Any]:
    """Appreciation, on the one thing the session is about, unprompted."""
    candidate = (f"{move_san} -- that is exactly what the position was "
                 f"offering, and you took it without being asked.")
    facts = _in_game_facts(fen_before, move_san, move_uci, 0)
    return _verified(candidate, facts, "Good -- that is the idea.")
