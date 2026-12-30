"""
Move Observation Deriver.

Reads existing stockfish_analysis.move_evaluations (+ optional
decryption_v5_data) and emits one structured behavioral observation per
USER move. No DB writes here — that's the backfill script's job. No
analyzer changes here — this is pure derivation from already-stored fields.

See docs/move_observations_scope.md for the data model + derivation
contract this implements.

Usage (pure function):
    obs_list = derive_observations_for_game(stockfish_analysis_dict,
                                             game_id, user_id,
                                             decryption_v5_data=None)
    # obs_list is a list of dicts, one per user move.
"""
from datetime import datetime, timezone
from functools import lru_cache
import hashlib
import json
import statistics
from pathlib import Path
from typing import Any, Dict, List, Optional

SCHEMA_VERSION = 29  # v29 (2026-12-30): `position_changes` on the row and on
# opponent_previous -- what the move changed on the board (a line opened by the
# square it left, a piece still loose, a piece that lost its last defender),
# from services/position_change.py. SCOPE_1_4_2 (HUMAN_COACHING_INTELLIGENCE),
# signed 30 Dec. Rows below 29 simply have no such field.
# v28 (2026-12-17): ignored_king_attack now has to show
# the king in the moment. It used to fire on "3+ squares near my king are
# attacked", which nearly every middlegame satisfies, with no test that the
# opponent threatened the king at all -- so it went on a move whose real threat
# was winning a loose bishop on the far side, and on a student's OWN missed
# mate. A v27 row's king_safety subtype can therefore be wrong and must be
# re-derived; no field changed meaning.
# v27 (2026-11-30): every observation now carries
# `detectors`, the verdict of every detector registered on the bus, with
# fired / skipped / errors kept apart. Additive: no existing field changed
# meaning, so a v26 row stays comparable, but a v26 row has no detector
# verdicts and must be re-derived to get them.
# v26 (2026-11-30): forcedness comes from the BOARD, not
# the cct_* flags. analysis_worker joins cct tags with tagged_by_ply.get(i)
# where i indexes move_evaluations, while cct_detector numbers `ply` as the
# full-game ply; that is only correct when move_evaluations carries opponent
# rows, and 14 of 24,188 documents (0.1%) do. Measured against the board on
# 1,238 moves: cct_is_capture wrong 36.6%, cct_is_check 14.8%, cct_forcing
# 46.5%. The register verdict agreed on 35.6% of moves, and of 464 that
# printed "Played in the wrong register" only 99 were supported, so 78.7% of
# that coaching line was wrong -- and wrong in the direction of criticising
# correct play. Every stored observation below v26 carries those flags and
# must be re-derived. Coverage RISES: fen_before and move_uci are on 100% of
# rows, against the ~13% that carried a cct flag.
# v25 (2026-11-28): a fork or skewer must be a SUBSTANTIVE
# shape before its payoff counts -- two attacked men, or one plus check; and a
# skewer's rear man must be a real piece. v24 proved the shape and proved 200cp
# and never linked them, so 58.0% of its skewers were a pawn behind the front
# man. Fork was measured UNAFFECTED: 0 of 349 withdrawn, because its one-man
# cases all come with check. Recall price on Lichess positives: fork 0.0 points,
# skewer 0.5.
# v24 (2026-11-28): skewer joins the opportunity denominator.
# The creating-side test already existed (verify_created_alignment, written for
# puzzle admission); what was missing was the loop over every legal move. Payoff
# from the same tactic_payoff. Pin stays out: 28.5% creation recall and a payoff
# that is deferred past three plies -- measured, not assumed.
# v23 (same day): fork joins the opportunity denominator,
# proved off the board by services/tactic_payoff.py instead of the engine's stored
# line. v22 (same day): tactic_opportunity on every user move --
# the first OPPORTUNITY DENOMINATOR besides destination_safety_exact. Before this
# a missed tactic was a numerator with nothing under it: 79,277 missed_pattern rows
# recorded only what went wrong, so "he missed 1,073 forks" could not be turned
# into a rate and therefore could not be compared between players, tracked over
# time, or used to decide whether a drill is still needed. Reads the chance off
# the board with no engine time (services/tactic_opportunity.py), 0.89 ms a move.
# v21 (2026-11-13): tactic_tags on every user move and on
# opponent_previous -- missed / found / allowed, proved by the gated board provers
# (services/tactic_tags.py, docs/observation_detectors_scope.md). Before this,
# a fork was never named: missed forks fell into missed_tactic, and the found side
# (tactical_pattern_executed) fired on 1 of Mohit's 26,415 moves.
# v20 (2026-09-26): v20 (2026-09-26): time flags measured against the
# player's own pace. v19 (2026-09-22): positional state stored per move.
#
# v20 is a bump because the DERIVATION changed, not the shape: the
# backfill skips any row already at the current version, so without it
# the corrected time flags would reach only rows that happened to be
# stale for some other reason. Measured on 500 games before the bump:
# 12,333 of 16,723 observations would have been left on the old rule.
# v16 introduced strict SEE for simple_hang. Schemas <16 are pre-SEE and must
# never enter PIC diagnosis/proof. v17 retains that detector and adds the
# comparable-decision fact validated in docs/simple_hang_corpus_evidence.md.

D_LIVE_FACT_VERSION = "piece_safety.d_live.v1"
D_LIVE_SEE_FLOOR_CP = 150
D_LIVE_CP_LOSS_FLOOR = 150
# Bumped to 24.0 on 2026-11-28. It had been left at 21.0 while the schema
# moved to 22, 23 and 24, so the identity named a deriver that no longer
# existed. Nothing outside this module and its test reads it -- grepped --
# so no stored comparison breaks; it is kept level with SCHEMA_VERSION.
DERIVER_SEMANTIC_VERSION = "move_observation_deriver.29.0"


@lru_cache(maxsize=1)
def _deriver_identity_json() -> str:
    """Return the canonical semantic manifest once per process."""
    backend_root = Path(__file__).resolve().parent.parent
    dependency_paths = {
        "move_observation_deriver": Path(__file__).resolve(),
        "material_safety": backend_root
        / "coach_play"
        / "coach_blunder_guard.py",
        "opponent_threat": backend_root
        / "services"
        / "opponent_threat_detector.py",
        # v21: the tactic tags and every prover they call.
        "tactic_tags": backend_root / "services" / "tactic_tags.py",
        "tactic_opportunity": backend_root / "services" / "tactic_opportunity.py",
        # v24: the two engine-free modules the opportunity verdict now rests
        # on. They were missing and the identity was therefore a lie: this
        # manifest exists so a stored row can be traced to the code that made
        # it, and `tactic_payoff` is what DECIDES whether a fork or skewer
        # counted as a chance at all. Changing its threshold or its search
        # would have moved every chance count while leaving the identity
        # byte-identical, so nothing would have signalled a re-derive.
        # `shape_detectors` is the fork geometry, called straight from
        # tactic_opportunity.fork_candidates rather than through a prover.
        # (aligned_tactic_puzzle_proof, which proves a created skewer, is
        # already covered below as prover_aligned_tactic.)
        "tactic_payoff": backend_root / "services" / "tactic_payoff.py",
        "shape_detectors": backend_root / "services" / "shape_detectors.py",
        # v28: the cognitive_gap SUBTYPE classifiers, dispatched below. Same
        # "identity is a lie" hole as v24: this module decides the subtype
        # stored on the row, so tightening ignored_king_attack (it used to fire
        # on any 3 attacked squares near the king, with no test that the
        # opponent threatened the king at all) moves stored rows while leaving
        # the manifest byte-identical, and nothing signals the re-derive.
        "cognitive_gap_subtypes": backend_root / "services" / "cognitive_gap_subtypes.py",
        # v29: the board facts stored as `position_changes`.
        "position_change": backend_root / "services" / "position_change.py",
        **{
            f"prover_{name}": backend_root / "services" / f"{name}_puzzle_proof.py"
            for name in ("forced_mate", "back_rank_mate", "fork",
                         "discovered_attack", "aligned_tactic", "free_piece")
        },
    }
    dependencies = {}
    for name, path in sorted(dependency_paths.items()):
        dependencies[name] = {
            "path": path.relative_to(backend_root).as_posix(),
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        }
    manifest = {
        "semantic_version": DERIVER_SEMANTIC_VERSION,
        "schema_version": SCHEMA_VERSION,
        "dependencies": dependencies,
    }
    canonical = json.dumps(
        manifest,
        sort_keys=True,
        separators=(",", ":"),
    )
    identity = {
        **manifest,
        "manifest_sha256": hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
    }
    return json.dumps(identity, sort_keys=True, separators=(",", ":"))


def current_deriver_identity() -> Dict[str, Any]:
    """Return a defensive copy of the current deterministic identity."""
    return json.loads(_deriver_identity_json())


# ---------------- Small helpers -----------------------------------------

def _positional_state(mv: dict, user_color: str) -> dict:
    """Board-only positional state for the player, after their move.

    Never raises: a malformed stored FEN must not cost the whole
    observation, and a missing snapshot is honestly absent rather than
    silently zero.
    """
    fen = mv.get("fen_after") or mv.get("fen_before")
    if not fen:
        return {}
    try:
        import chess
        from services.positional_snapshot import positional_snapshot

        board = chess.Board(fen)
        color = chess.WHITE if user_color == "white" else chess.BLACK
        return positional_snapshot(board, color)
    except Exception:  # noqa: BLE001 - one bad FEN must not empty the row
        return {}


def _classify_phase(move_number: int) -> str:
    if move_number <= 15:
        return "opening"
    if move_number <= 35:
        return "middlegame"
    return "endgame"


def _is_good_enough(mv: Dict[str, Any]) -> bool:
    """Did the user effectively address what the position demanded?"""
    ev = mv.get("evaluation")
    cp_loss = mv.get("cp_loss") or 0
    return ev in ("best", "excellent", "good", "brilliant") and cp_loss < 50


def _safe_cp(value: Any) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _derive_d_live_fact(mv: Dict[str, Any]) -> Dict[str, Any]:
    """Derive the canonical piece_safety.d_live.v1 fact for one move.

    Eligibility and outcome are deliberately separate from `simple_hang`.
    `simple_hang` remains a high-precision positive diagnosis; D_live records
    every comparable destination-safety decision, including handled ones.
    """
    fact: Dict[str, Any] = {
        "version": D_LIVE_FACT_VERSION,
        "derivation_status": "ok",
        "eligible": False,
        "outcome": "not_eligible",
        "moved_piece": None,
        "legal_destination_captures": 0,
        "destination_see_cp": 0,
        "stockfish_cp_loss": _safe_cp(mv.get("cp_loss")),
    }
    fen = mv.get("fen_before")
    uci = str(mv.get("move_uci") or "")
    if not fen or len(uci) < 4:
        fact["derivation_status"] = "unavailable"
        fact["reason"] = "missing_position"
        return fact

    try:
        import chess
        from coach_play.coach_blunder_guard import see_gain

        board = chess.Board(fen)
        move = chess.Move.from_uci(uci)
        if move not in board.legal_moves:
            fact["derivation_status"] = "unavailable"
            fact["reason"] = "illegal_move"
            return fact
        moved_piece = board.piece_at(move.from_square)
        if moved_piece is None:
            fact["derivation_status"] = "unavailable"
            fact["reason"] = "missing_piece"
            return fact

        fact["moved_piece"] = chess.piece_name(moved_piece.piece_type)
        if moved_piece.piece_type not in (
            chess.KNIGHT,
            chess.BISHOP,
            chess.ROOK,
            chess.QUEEN,
        ):
            fact["reason"] = "piece_not_eligible"
            return fact

        board_after = board.copy()
        board_after.push(move)
        captures = [
            reply
            for reply in board_after.legal_moves
            if board_after.is_capture(reply) and reply.to_square == move.to_square
        ]
        fact["legal_destination_captures"] = len(captures)
        if not captures:
            fact["reason"] = "not_legally_capturable"
            return fact

        destination_see = max(
            0,
            max(see_gain(board_after, reply) for reply in captures),
        )
        fact["eligible"] = True
        fact["destination_see_cp"] = destination_see
        fact["outcome"] = (
            "miss"
            if destination_see >= D_LIVE_SEE_FLOOR_CP
            and fact["stockfish_cp_loss"] >= D_LIVE_CP_LOSS_FLOOR
            else "handled"
        )
        return fact
    except Exception:
        fact["derivation_status"] = "unavailable"
        fact["reason"] = "derivation_error"
        return fact


def _classify_register(mv: Dict[str, Any],
                       facts: Optional[Dict[str, bool]] = None) -> Optional[str]:
    """forcing_when_best_was_forcing | quiet_when_best_was_quiet | wrong_register | None"""
    facts = facts if facts is not None else _forcing_facts_of(mv)
    if facts is None or facts.get("best_forcing") is None:
        # No board to stand on, or no legal best move to compare against.
        # The cct_* flags are NOT used as a fallback: measured 2026-11-30
        # they make this verdict wrong on 64.4% of moves, so falling back
        # would mean preferring a known-wrong answer to no answer.
        return None
    user_played_forcing = bool(facts["played_forcing"])
    best_was_forcing = bool(facts["best_forcing"])
    had_forcing_options = bool(facts["had_forcing_options"])

    if not had_forcing_options:
        return None  # no decision to make about register
    if best_was_forcing and user_played_forcing:
        return "forcing_when_best_was_forcing"
    if (not best_was_forcing) and (not user_played_forcing):
        return "quiet_when_best_was_quiet"
    return "wrong_register"


def _build_opponent_previous(prev_mv: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Snapshot of opponent's previous move for context.

    v3: created_threat now derived via python-chess when the analyzer's
    stored `threat` field is null (which is ~always). Uses fen_before +
    move_uci to compute what target squares the opponent's move newly
    attacks. See services.opponent_threat_detector.
    """
    if not prev_mv:
        return None

    # First check the stored field
    stored_threat = prev_mv.get("threat")

    # Derive threats from the board if stored field is missing
    derived_threats: list = []
    if stored_threat is None:
        try:
            from services.opponent_threat_detector import detect_threats
            derived_threats = detect_threats(
                prev_mv.get("fen_before"),
                prev_mv.get("move_uci"),
            )
        except Exception:
            derived_threats = []

    created_threat = stored_threat is not None or bool(derived_threats)
    threat_squares = [t["square"] for t in derived_threats] if derived_threats else (
        [stored_threat] if stored_threat else []
    )

    # Also note if the derived threat included a "free piece" (undefended target)
    has_free_piece_threat = any(t.get("is_free") for t in derived_threats)
    has_fork = any(t.get("is_fork_component") for t in derived_threats)

    return {
        "move_san": prev_mv.get("move"),
        "created_threat": created_threat,
        "threat_squares": threat_squares,
        "has_free_piece_threat": has_free_piece_threat,
        "has_fork": has_fork,
        "was_capture": "x" in (prev_mv.get("move") or ""),  # SAN heuristic
        "was_check": (prev_mv.get("move") or "").endswith("+") or (prev_mv.get("move") or "").endswith("#"),
        "blundered": prev_mv.get("evaluation") == "blunder",
        "cp_loss": prev_mv.get("cp_loss") or 0,
        # Their move's tactics (missed / found / allowed), proved on the board.
        # Kept here, inside the next user record, as the June design keeps the
        # opponent's move; their final move of a game has no next user record.
        "tactic_tags": _tactic_tags_for(prev_mv),
        # v29: what their move changed on the board, the same facts the
        # student's own row carries (services/position_change.py).
        "position_changes": _position_changes(prev_mv),
    }


def _position_changes(mv: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """services.position_change.changes for one stored move, or [] when the
    move has no position or no uci. Never raises: a fact we cannot compute is
    left out, not guessed."""
    if not mv or not mv.get("fen_before"):
        return []
    try:
        from services.position_change import changes
        uci = mv.get("move_uci")
        if not uci and mv.get("move"):
            # Older analyses store only the SAN; read it on its own board.
            import chess
            uci = chess.Board(mv["fen_before"]).parse_san(str(mv["move"])).uci()
        return changes(mv.get("fen_before"), uci) if uci else []
    except Exception:                                      # noqa: BLE001
        return []


def _threat_kinds(threats: List[Dict[str, Any]]) -> set:
    """detect_threats output as kinds; a plain check is its own kind."""
    kinds = set()
    for t in threats or ():
        if t.get("type") == "check":
            continue
        if t.get("is_fork_component"):
            kinds.add("fork")
        elif t.get("type") == "free_piece":
            kinds.add("free_pawn" if t.get("piece") == "P" else "free_piece")
        else:
            kinds.add("undervalue_attack")
    if any(t.get("type") == "check" for t in threats or ()):
        kinds.add("check_with_attack" if len(threats) > 1 else "check")
    return kinds


def _threat_met(prev_mv: Optional[Dict[str, Any]],
                mv: Dict[str, Any]) -> Optional[bool]:
    """Is every threat the opponent's last move made gone after his move?

    Milestone 1, defect 8 (2026-12-16), ported from 1C's board check
    (FOUNDATION/m1/queries/1C_patterns.py `defend`). responded_to_threat /
    ignored_opponent_threat used to grade the MOVE (_is_good_enough), not the
    threat: 3.Nc3 defending e4 after 2...Nf6 read "ignored" because the move
    was an inaccuracy. On the cohort the pair agreed with the board on 2,222
    of 3,437 moves; 808 said "ignored" with the threat gone.

    Gone = the opponent's same move, played into the position he left,
    threatens nothing of that kind any more (detect_threats re-run), or he
    took the piece that made it. A mate threat is gone when the opponent has
    no mate in one after his move. A plain check is met by any legal move.
    None = cannot judge (no previous move, the rows do not join up, castling
    or en passant, or the square is now taken): not measured, never "no".
    """
    if not prev_mv or not prev_mv.get("fen_before") or not prev_mv.get("move_uci"):
        return None
    if not mv.get("fen_before") or not mv.get("move_uci"):
        return None
    try:
        import chess
        from services.opponent_threat_detector import detect_threats
        from services.tactic_opportunity import mate_in_one_moves
        before_opp = chess.Board(prev_mv["fen_before"])
        opp = chess.Move.from_uci(str(prev_mv["move_uci"]))
        board = chess.Board(mv["fen_before"])
        move = chess.Move.from_uci(str(mv["move_uci"]))
        if opp not in before_opp.legal_moves or move not in board.legal_moves:
            return None
        joined = before_opp.copy(stack=False)
        joined.push(opp)
        if joined.board_fen() != board.board_fen():
            return None
        threats = detect_threats(before_opp.fen(), opp.uci())
        kinds = _threat_kinds(threats)
        after = board.copy(stack=False)
        after.push(move)
        if not board.is_check():
            passed = board.copy(stack=False)
            passed.push(chess.Move.null())
            if mate_in_one_moves(passed):
                kinds.add("mate_threat")
        if not kinds:
            return None
        left_kinds = None
        if kinds - {"mate_threat", "check"}:
            if before_opp.is_castling(opp) or before_opp.is_en_passant(opp):
                return None
            piece = before_opp.piece_at(opp.from_square)
            landed = chess.Piece(opp.promotion, piece.color) if opp.promotion else piece
            if after.piece_at(opp.to_square) != landed:
                left_kinds = set()           # he took the piece that made the threat
            elif after.piece_at(opp.from_square) is not None:
                return None
            else:
                replay = after.copy(stack=False)
                replay.remove_piece_at(opp.to_square)
                replay.set_piece_at(opp.from_square, piece)
                replay.turn = piece.color
                replay.ep_square = None
                left_kinds = _threat_kinds(detect_threats(replay.fen(), opp.uci()))
        for kind in kinds:
            if kind == "mate_threat":
                if mate_in_one_moves(after):
                    return False
            elif kind == "check":
                continue
            elif kind == "check_with_attack":
                if left_kinds - {"check"}:
                    return False
            elif kind in left_kinds:
                return False
        return True
    except Exception:                                              # noqa: BLE001
        # One position may never take the deriver down; unjudged, not "no".
        return None


def _tactic_opportunity_for(mv: Optional[Dict[str, Any]],
                            prev_mv: Optional[Dict[str, Any]] = None
                            ) -> Optional[Dict[str, Any]]:
    """Was a proved tactic available, and did the player take it?

    The pair (eligible, fires) is what makes a RATE possible: eligible counts
    the chance, fires counts the miss. `tactic_tags` cannot do this job -- its
    found and missed sides are gated on disjoint cp_loss bands, so found+missed
    is not a denominator (services/idea_knowledge.py records the measurement).

    Returns None when the position cannot be read. A zero chance and an
    unreadable board are different facts and must not collapse into one row.
    """
    if not mv or not mv.get("fen_before"):
        return None
    try:
        from services.tactic_opportunity import opportunities
        # The engine witness is what separates the board fact from the
        # coaching claim. Without it `coachable` stays None -- not measured --
        # rather than silently reading as "no".
        return opportunities(
            mv["fen_before"], mv.get("move_uci"),
            engine={"best_move_uci": mv.get("best_move_uci"),
                    "evaluation": mv.get("evaluation"),
                    "cp_loss": mv.get("cp_loss")},
            # The opponent's last move, so a recapture that only evens a
            # trade is not read as a free piece (Milestone 1, defect 2).
            previous=({"fen_before": prev_mv.get("fen_before"),
                       "move_uci": prev_mv.get("move_uci")} if prev_mv else None),
        )
    except Exception:                                              # noqa: BLE001
        # A denominator must never take the analysis pipeline down. A missing
        # row reads as "not measured", which is true, rather than as a zero.
        return None


def _tactic_tags_for(mv: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Board-proved tactic tags for one stored move evaluation. A failure here
    must never cost the observation, so any error is an empty list."""
    if not mv or not mv.get("fen_before") or not mv.get("move"):
        return []
    try:
        from services.tactic_tags import tag_move
        tags = tag_move(
            mv["fen_before"], mv["move"],
            best=mv.get("best_move"),
            pv_after_best=mv.get("pv_after_best") or [],
            pv_after_played=mv.get("pv_after_played") or [],
            cp_loss=mv.get("cp_loss") or 0,
        )
    except Exception:                                    # noqa: BLE001
        return []
    # Keep what a caption, an arrow and a count need; drop the long replays.
    keep = ("motif", "kind", "move", "at_ply", "concept_id", "prover_version", "version")
    slim = []
    for t in tags:
        row = {k: t.get(k) for k in keep}
        facts = (t.get("verifier_facts") or t.get("detector_facts") or [{}])[0] or {}
        row["facts"] = json.loads(json.dumps(
            {k: v for k, v in facts.items()
             if k not in ("replayed_uci", "replayed_san", "events")},
            default=str))                    # plain JSON: lists, not tuples
        slim.append(row)
    return slim


def _index_v5_by_move_number(v5_data: Optional[List[Dict[str, Any]]]) -> Dict[int, Dict[str, Any]]:
    out = {}
    for entry in (v5_data or []):
        mn = entry.get("move_number")
        if isinstance(mn, int) and entry.get("is_user_move"):
            out[mn] = entry
    return out


# ---------------- Piece-safety subtype + severity classifier -------------
# See docs/piece_safety_subtype_scope.md for the full contract.

_PIECE_VALUES = {"p": 100, "n": 300, "b": 300, "r": 500, "q": 900, "k": 0}
_SEVERITY_LEVELS = ["minor", "moderate", "critical"]
_PS_BASE_SEVERITY = {
    "threat_ignored":    "moderate",
    "tactical_seq_loss": "moderate",
    "simple_hang":       "critical",
    "quiet_blunder":     "moderate",   # non-forcing high-cp loss, not a literal hang
    "small_slip":        "minor",
}


def _san_indicates_capture(san: str) -> bool:
    """SAN 'x' → capture. Robust fallback for the analyzer's unreliable
    cct_is_capture flag (which returns False for real captures like
    Rxc3, Qxc8 in some analyses)."""
    return isinstance(san, str) and "x" in san


def _forcing_facts(fen_before: str, move_uci: str,
                   best_move_uci: Optional[str]) -> Optional[Dict[str, bool]]:
    """Forcedness from the BOARD, replacing the misaligned cct_* flags.

    WHY. analysis_worker.py joins cct tags onto move_evaluations with
    `tagged_by_ply.get(i)` where i indexes move_evaluations, while
    cct_detector numbers `ply` as the FULL-GAME ply. That is only correct
    when move_evaluations holds one entry per ply, opponent moves included.
    Measured 2026-11-30: 14 of 24,188 analysis documents (0.1%) carry any
    opponent row, so for essentially the whole corpus index == user-move
    index and the tag for ply i lands on a different move.

    Measured against the board on 1,238 moves: cct_is_capture wrong 36.6%,
    cct_is_check wrong 14.8%, cct_forcing wrong 46.5%. The register verdict
    built from them agreed with the board on 35.6% of moves, and of 464
    moves that printed "Played in the wrong register" only 99 were
    supported -- 78.7% of that coaching line was wrong, and it ran in the
    direction of criticising correct play.

    This needs no engine and no new stored field: fen_before, move_uci and
    best_move_uci are each present on 100% of the user's rows. Coverage
    therefore RISES from the ~13% of moves that carry a cct flag to every
    move, rather than falling.

    "Forcing" keeps the definition this file already treats as true at
    _san_indicates_capture and its caller -- a capture or a check -- but
    asks the board, so en passant and promotion-with-check are right
    instead of inferred from notation.

    Returns None when the position cannot be read. A verdict that cannot be
    supported is not emitted; it is not silenced, because the board path
    covers far more moves than the flags ever did.
    """
    if not fen_before or not move_uci:
        return None
    import chess
    try:
        board = chess.Board(str(fen_before))
        played = chess.Move.from_uci(str(move_uci))
    except (ValueError, TypeError, AssertionError):
        return None
    if played not in board.legal_moves:
        return None

    def _forcing(mv) -> bool:
        return bool(board.is_capture(mv) or board.gives_check(mv))

    best = None
    if best_move_uci:
        try:
            cand = chess.Move.from_uci(str(best_move_uci))
            if cand in board.legal_moves:
                best = cand
        except (ValueError, TypeError):
            best = None

    return {
        "played_capture": bool(board.is_capture(played)),
        "played_check": bool(board.gives_check(played)),
        "played_forcing": _forcing(played),
        "best_forcing": _forcing(best) if best is not None else None,
        "had_forcing_options": any(_forcing(m) for m in board.legal_moves),
    }


def _forcing_facts_of(mv: Dict[str, Any]) -> Optional[Dict[str, bool]]:
    """Same, read off a move_evaluations row."""
    return _forcing_facts(mv.get("fen_before"), mv.get("move_uci"),
                          mv.get("best_move_uci") or mv.get("best_move"))


# --------------------------------------------------------------------------
# The detector bus. Imported lazily and guarded, because this file runs on
# every analysed game and a detector must never be able to stop a game
# deriving. DETECTOR_BUS=off turns it off without a deploy.
# --------------------------------------------------------------------------

# Observation keys computed from what the move turned out to be.
#
# P0 of the 2026-12-02 technical rulings: outcome-derived facts are fine
# as retrospective description and as supervised training LABELS, and are
# forbidden as inputs to anything predicting the same decision, or as a
# slice conditioning a claim about it.
#
# Listed here so the prohibition is checkable rather than remembered.
# tests/test_outcome_leakage.py asserts every name here is absent from
# the pre-move detector bus inputs, and that the guard in
# services/behaviour_conditioned_rate.py refuses them.
RETROSPECTIVE_OBSERVATION_KEYS = frozenset({
    # is_critical is set by four triggers and all four read the outcome:
    # cp_loss>=100 / evaluation in (blunder, mistake); a mate swing off
    # mate_info; an eval swing >=120; and a gap analysis of the played
    # move. Measured in prod 2026-11-30: 100% of >=100cp errors are
    # marked critical and 90.6% of critical moves are >=100cp errors.
    "is_critical",
    "critical_reason",
    # See the long note at its computation: 16 of 19 fires come from the
    # turning_point trigger, so it reads "his move produced a large
    # favourable swing and was the best move".
    "found_best_in_critical",
})

_BUS_READY = None


def _bus_enabled() -> bool:
    import os
    return os.environ.get("DETECTOR_BUS", "on").lower() not in (
        "0", "off", "false", "no")


def _run_detector_bus(mv: Dict[str, Any],
                      prev_mv: Optional[Dict[str, Any]] = None
                      ) -> Dict[str, Any]:
    """Run every registered detector against one stored move row.

    `prev_mv` is the opponent's preceding row, which the caller already
    has in hand for `_build_opponent_previous`. Passing it here is what
    lets a detector reason about an in-between move at all.
    """
    global _BUS_READY
    empty = {"fired": {}, "skipped": {}, "errors": {}}
    if not _bus_enabled():
        return empty
    fen, uci = mv.get("fen_before"), mv.get("move_uci")
    if not fen or not uci:
        return empty
    try:
        if _BUS_READY is None:
            from services import detector_bus as _db
            import services.detector_catalogue  # noqa: F401
            _BUS_READY = _db
        import chess as _chess
        board = _chess.Board(str(fen))
        move = _chess.Move.from_uci(str(uci))
        if move not in board.legal_moves:
            return empty
        prev_move = None
        prev_uci = (prev_mv or {}).get("move_uci")
        if prev_uci:
            try:
                prev_move = _chess.Move.from_uci(str(prev_uci))
            except Exception:                                  # noqa: BLE001
                prev_move = None
        # The position BEFORE the opponent's move. A row asking what the
        # opponent's move CHANGED needs both sides of it, and a move
        # cannot be un-pushed here: this board came from a FEN and its
        # stack is empty. The previous row already carries the FEN (it is
        # read a few hundred lines up for the opponent summary), so this
        # costs one Board construction and is the difference between
        # CG-05-10 answering and being skipped forever.
        prev_board = None
        prev_fen = (prev_mv or {}).get("fen_before")
        if prev_fen:
            try:
                prev_board = _chess.Board(str(prev_fen))
                if prev_move is not None and prev_move not in prev_board.legal_moves:
                    # The stored pair disagrees with itself. A novelty
                    # test run against the wrong position would answer
                    # confidently and wrongly, so withhold it.
                    prev_board = None
            except Exception:                                  # noqa: BLE001
                prev_board = None
        ctx = _BUS_READY.MoveContext(board=board, move=move, row=mv,
                                     prev_move=prev_move,
                                     prev_board=prev_board)
        return _BUS_READY.run_move_detectors(ctx)
    except Exception as exc:                                   # noqa: BLE001
        return {"fired": {}, "skipped": {}, "errors": {"_bus": str(exc)}}


def _is_king_move(fen_before: str, move_uci: str) -> bool:
    """Was the piece moved a king? King moves that lose material are
    king-safety issues, not piece-safety."""
    if not fen_before or not move_uci or len(move_uci) < 4:
        return False
    try:
        import chess
        board = chess.Board(fen_before)
        piece = board.piece_at(chess.Move.from_uci(move_uci).from_square)
        return piece is not None and piece.piece_type == chess.KING
    except Exception:
        return False


def _piece_is_hanging_after_move(
    fen_before: str, move_uci: str, floor_cp: int = 150
) -> Optional[bool]:
    """After the user makes the move, does it hang material — i.e. can the
    opponent win >= floor_cp in a single capture sequence (Static Exchange
    Evaluation)?

    Returns None if we can't tell (bad FEN, illegal move).

    v3 (2026-07-05): upgraded from a raw attacker>defender COUNT to proper
    SEE. The count version over-fired ~1/3 of the time — measured on the live
    corpus, only 66% of `simple_hang` events were real hangs under strict SEE.
    A bare count ignores piece VALUES and exchange order: a square with 2
    attackers vs 1 defender is NOT a hang if the cheapest attacker is worth
    more than it wins back (e.g. a pawn defended by a pawn, "attacked" by a
    rook and a queen — capturing loses the opponent material). SEE sorts by
    least-valuable attacker and models the option to stop capturing, so it
    only fires on a real net material loss. It also catches a hang on ANY
    square (a piece left hanging elsewhere), not just the destination.

    Reuses `material_hung_after` from coach_blunder_guard — the single source
    of truth for one-move material safety across the codebase."""
    if not fen_before or not move_uci or len(move_uci) < 4:
        return None
    try:
        import chess
        from coach_play.coach_blunder_guard import material_hung_after
        board = chess.Board(fen_before)
        mv = chess.Move.from_uci(move_uci)
        if mv not in board.legal_moves:
            return None
        worst, _ = material_hung_after(board, mv)
        return worst >= floor_cp
    except Exception:
        return None


def _opp_captured_users_piece(
    user_mv: Dict[str, Any], opp_next: Optional[Dict[str, Any]]
) -> bool:
    """Did opponent's next move capture on the square user just moved to?"""
    if not opp_next:
        return False
    user_uci = user_mv.get("move_uci") or ""
    opp_uci = opp_next.get("move_uci") or ""
    if len(user_uci) < 4 or len(opp_uci) < 4:
        return False
    if user_uci[2:4] != opp_uci[2:4]:
        return False
    return _san_indicates_capture(opp_next.get("move") or "") or bool(opp_next.get("cct_is_capture"))


def _material_value_captured(opp_next: Optional[Dict[str, Any]]) -> int:
    """Piece value the opponent's next move captured (0 if no capture / unknown).
    Uses python-chess against the FEN stored on opp_next."""
    if not opp_next:
        return 0
    try:
        import chess
        fen = opp_next.get("fen_before")
        uci = opp_next.get("move_uci")
        if not fen or not uci or len(uci) < 4:
            return 0
        board = chess.Board(fen)
        move = chess.Move.from_uci(uci)
        if not board.is_capture(move):
            return 0
        # En-passant target isn't on to_square
        if board.is_en_passant(move):
            return _PIECE_VALUES["p"]
        target = board.piece_at(move.to_square)
        if not target:
            return 0
        return _PIECE_VALUES.get(target.symbol().lower(), 0)
    except Exception:
        return 0


def _classify_piece_safety_subtype(
    mv: Dict[str, Any],
    opponent_previous: Optional[Dict[str, Any]],
    opp_next: Optional[Dict[str, Any]],
) -> Optional[str]:
    """Classify a piece_safety event into a verified subtype.

    Returns None if the event should be DROPPED from piece_safety (e.g.,
    it was a king move — that's king_safety, not piece_safety).

    v2 (2026-07-02) — board-verified after Mohit found 86% mislabel rate:
      - was_capture uses SAN 'x' as source of truth (analyzer flag lies)
      - king moves get DROPPED (return None)
      - simple_hang REQUIRES python-chess to confirm the destination
        square has more attackers than defenders

    Order: king filter → threat_ignored → tactical_seq_loss → simple_hang
           → small_slip
    """
    cp_loss = mv.get("cp_loss") or 0
    san = mv.get("move") or ""
    fen = mv.get("fen_before")
    uci = mv.get("move_uci")

    # ── Drop king moves entirely — that's king_safety, not piece_safety
    if _is_king_move(fen, uci):
        return None

    # ── Real was_capture + was_forcing (SAN is source of truth; the
    # analyzer's cct_is_capture / cct_forcing flags are unreliable —
    # both were caught mislabeling ~13% of Parth's moves on 2026-07-02).
    was_capture = _san_indicates_capture(san)
    was_forcing = was_capture or san.endswith("+") or san.endswith("#")

    # threat_ignored fires ONLY when user did NOT respond forcefully.
    # A capture IS a response (right or wrong) — those route to
    # tactical_seq_loss below. Only quiet moves that leave the threat
    # unaddressed count as "ignoring."
    if (opponent_previous and opponent_previous.get("created_threat")
            and cp_loss >= 200 and not was_capture and not was_forcing):
        return "threat_ignored"
    if (was_forcing or was_capture) and cp_loss >= 150:
        return "tactical_seq_loss"
    # simple_hang REQUIRES board verification — the piece must actually be
    # attacked more than defended after the move.
    if (not was_forcing) and (not was_capture) and cp_loss >= 200:
        hanging = _piece_is_hanging_after_move(fen, uci)
        if hanging is True:
            return "simple_hang"
        # High cp, quiet move, but NOT board-verified as hanging — this is
        # a positional/strategic blunder, not a literal hang. Require a
        # LARGE cp_loss (>= 400) to be sure — otherwise the analyzer's
        # cognitive_gap tag is likely mis-attributed and coaching gets fuzzy.
        # (2026-07-03 R5: was 200, tightened after Shobhit-style fork
        # blunders showed cp=200-350 with dest_hanging=False.)
        if cp_loss >= 400:
            return "quiet_blunder"
        return "small_slip"
    return "small_slip"


def _classify_piece_safety_severity(
    subtype: str,
    mv: Dict[str, Any],
    opp_next: Optional[Dict[str, Any]],
) -> str:
    """Base severity from subtype; promote one level if ANY:
       A. execution_quality == "blunder"
       B. opp captures user's piece and material ≥ 300cp
       C. cp_loss ≥ 400 AND eval_before ≥ -300 (very bad, not already hopeless)
    """
    sev = _PS_BASE_SEVERITY.get(subtype, "minor")
    idx = _SEVERITY_LEVELS.index(sev)

    cp_loss = mv.get("cp_loss") or 0
    # Stored white-relative: "not already hopeless" is from the mover's side.
    from services.cognitive_gap_subtypes import mover_cp
    eval_before = mover_cp(mv, mv.get("eval_before"))
    if eval_before is None:
        eval_before = 0

    promote = False
    if mv.get("evaluation") == "blunder":
        promote = True
    elif _opp_captured_users_piece(mv, opp_next) and _material_value_captured(opp_next) >= 300:
        promote = True
    elif cp_loss >= 400 and eval_before >= -300:
        promote = True

    if promote:
        idx = min(idx + 1, len(_SEVERITY_LEVELS) - 1)
    return _SEVERITY_LEVELS[idx]


def _generate_coaching_takeaway(obs: Dict[str, Any]) -> str:
    """One-line human-readable takeaway from the structured observation.

    Deliberately template-based, not LLM-based — this runs over 9,500
    games and we want it deterministic + cheap. The LLM layer can polish
    these later if surfaced to users.
    """
    if obs.get("ignored_opponent_threat") and obs.get("execution_quality") in ("blunder", "mistake"):
        return f"Missed opponent's threat from {obs['opponent_previous']['move_san']} and {obs['execution_quality']}-ed."
    if obs.get("missed_opponent_blunder"):
        return f"Opponent blundered with {obs['opponent_previous']['move_san']}; you didn't punish it."
    if obs.get("punished_opponent_blunder"):
        return f"Opponent blundered with {obs['opponent_previous']['move_san']}; you punished it correctly."
    if obs.get("found_best_in_critical"):
        return "Found the best move in a critical moment."
    if obs.get("execution_quality") == "brilliant":
        return f"Brilliant move ({obs['move_san']})."
    if obs.get("tactical_pattern_executed"):
        return f"Executed a {obs['tactical_pattern_executed']} pattern."
    if obs.get("concept_used"):
        return f"Applied {obs['concept_used'].replace('_', ' ')}."
    if obs.get("execution_quality") == "blunder":
        pat = obs.get("missed_pattern")
        return f"Blunder ({obs['cp_loss']}cp loss" + (f", {pat})." if pat else ").")
    if obs.get("execution_quality") == "mistake":
        return f"Mistake ({obs['cp_loss']}cp loss)."
    if obs.get("decision_register") == "wrong_register":
        return "Played in the wrong register — forcing vs quiet mismatch."
    if obs.get("execution_quality") == "inaccuracy":
        # Small fallback so inaccuracies don't go uncoached. We don't have a
        # specific cognitive_gap (that fires mostly for blunder/mistake), but
        # we can still note it for the per-move record.
        return f"Inaccuracy ({obs['cp_loss']}cp loss) — close to best but not quite."
    return ""  # routine good/best move, nothing notable


# ---------------- The main derivation function ---------------------------

# Fast "for this player, in this game". Taken from the measured distribution of
# each move's time against the player's own median move in that game:
#
#     p10 0.27x   q1 0.52x   median 1.00x   q3 2.00x   p90 3.88x
#
# 0.25x is that p10, rounded -- the fastest tenth of a player's own moves. It
# flags 989 of 42,604 mistakes corpus-wide (2.3%). The looser cuts were
# measured too and rejected: 0.33x gives 2,051 (4.8%) and 0.52x gives 4,962
# (11.6%), but at the quartile "faster than usual" is too weak to say out loud,
# and this is an accusation about how someone played rather than a caption.
SNAP_PACE_RATIO = 0.25

# Below this, the clock was not really ticking -- an increment refresh, not a
# human decision. Kept from the previous version, where it was added after
# Parth's mv61 Kg7 at 0.1s showed up as impulse.
MIN_CREDIBLE_MOVE_SECONDS = 0.5

# A long think that still went wrong. Absolute on purpose: the claim is about
# the size of the investment, not its size relative to anything.
SLOW_THINK_SECONDS = 90


def _classify_time_flag(
    mv: Dict[str, Any],
    time_spent: Optional[float],
    time_left: Optional[float],
    user_color: str = "white",
    game_pace_seconds: Optional[float] = None,
) -> Optional[str]:
    """Per-move time flag. Returns None if the move doesn't hit any
    time-management pattern.

      - snap_decision       — a mistake played far faster than this player's
                              own pace in this game
      - time_pressure_blunder — <30s left and it was a blunder
      - slow_paralysis      — a long think that still went wrong

    WHAT CHANGED, 2026-09-26, and why.

    `impulsive_critical` required `is_critical` and under 3 seconds. Both were
    wrong:

      The `is_critical` half was VACUOUS. `is_critical` is set by `cp_loss >=
      100 or evaluation in (blunder, mistake)`, which the quality gate at the
      top of this function already guarantees. It was true on 11,984 of 11,984
      fires, so it tested nothing.

      The 3-second half was ABSOLUTE, and the median move in this corpus takes
      3.4 seconds. So in a fast game three seconds is a LONG think. Measured
      over all 11,984 fires: 14.6% were played at or SLOWER than that player's
      own pace for that game. They were told they moved impulsively for
      thinking longer than they usually do.

    So the test is now relative to the player's own pace in that game, which is
    the only thing "fast for you" can mean across bullet and rapid alike.

    `slow_paralysis` could never fire. It required `not was_critical`, and
    every mistake is critical by the definition above, so the branch was
    unreachable -- production holds zero of them against 11,984 and 489 of the
    other two. The contradiction is removed: a long think that still went wrong
    is exactly what it meant to catch.

    A NOTE ON WHAT THIS DOES NOT CLAIM. Measured across 42 players with enough
    data, mistakes are LESS rushed than ordinary moves -- 13.2% of mistakes are
    snap decisions against 23.5% of all moves -- and NOT ONE player makes their
    mistakes faster than their usual pace. So this flag marks individual moves
    where speed is a fair thing to point at. It is not evidence that a player
    is impulsive, and nothing should aggregate it into that claim.

    Coaching-relevance gate: skip moves where the user was ALREADY LOSING
    heavily (an impulsive move when you're down a queen isn't coachable).

    eval_before is stored from WHITE's perspective, so we sign-flip for
    black users. "Already losing heavily" = user_eval_before < -400.
    """
    quality = mv.get("evaluation")
    if quality not in ("mistake", "blunder"):
        return None

    # Coaching-relevance gate: skip when the blunder didn't change the
    # game's outcome. Two shapes to skip:
    #   (a) was already losing decisively AND still losing → not coachable
    #   (b) was already winning decisively AND still winning → not coachable
    # Both apply to the USER's perspective (sign-flip for black).
    eval_before = mv.get("eval_before")
    eval_after = mv.get("eval_after")
    if eval_before is not None and eval_after is not None:
        sign = 1 if user_color == "white" else -1
        user_eval_before = eval_before * sign
        user_eval_after = eval_after * sign
        # winning → still winning
        if user_eval_before > 300 and user_eval_after > 300:
            return None
        # losing → still losing
        if user_eval_before < -300 and user_eval_after < -300:
            return None
    if time_spent is not None and time_spent < MIN_CREDIBLE_MOVE_SECONDS:
        return None
    # Fast FOR THIS PLAYER. With no pace for the game there is no claim to
    # make, so nothing is flagged rather than falling back to an absolute
    # threshold -- the absolute threshold is the bug being fixed.
    if (
        time_spent is not None
        and game_pace_seconds
        and game_pace_seconds > 0
        and (time_spent / game_pace_seconds) < SNAP_PACE_RATIO
    ):
        return "snap_decision"
    if time_left is not None and time_left < 30 and quality == "blunder":
        return "time_pressure_blunder"
    if time_spent is not None and time_spent > SLOW_THINK_SECONDS:
        return "slow_paralysis"
    return None


def _time_flag_severity(flag: Optional[str], mv: Dict[str, Any]) -> Optional[str]:
    if flag is None:
        return None
    base = {"snap_decision": "critical",
            # legacy key: rows written before 2026-09-26 carry it
            "impulsive_critical": "critical",
            "time_pressure_blunder": "critical",
            "slow_paralysis": "moderate"}.get(flag, "minor")
    idx = ["minor", "moderate", "critical"].index(base)
    cp = mv.get("cp_loss") or 0
    eb = mv.get("eval_before") or 0
    if cp >= 400 and eb >= -300:
        idx = min(idx + 1, 2)
    return ["minor", "moderate", "critical"][idx]


def _development_decision(mv: Dict[str, Any], user_color: str) -> Optional[str]:
    """Run the existing concept:coached_development detector on one move.

    Measured 2026-11-10 (docs/player_causes_findings_2026_11_10.md): whether a
    player develops a knight or bishop when that is the engine's move is the
    most stable per-player trait found (split-half r 0.89), so it is stored.
    """
    fen, uci = mv.get("fen_before"), mv.get("move_uci")
    if not fen or not uci:
        return None
    try:
        import chess as _chess
        from services.cognitive_gap_subtypes import _best_move_uci
        from services.concept_detectors.coach_principles import (
            detect_coached_development_application,
        )
        board = _chess.Board(fen)
        return detect_coached_development_application(
            board, _chess.Move.from_uci(uci),
            _chess.WHITE if user_color == "white" else _chess.BLACK,
            move_number=mv.get("move_number"),
            best_move_san=mv.get("best_move"),
            best_move_uci=_best_move_uci(mv),
            cp_loss=mv.get("cp_loss"),
            mate_info=mv.get("mate_info"),
        )
    except Exception:
        return None


def _plain_label(mv: Dict[str, Any]) -> Dict[str, Any]:
    """The row with its quality label as plain text.

    The worker hands this file its in-memory rows, where `evaluation` is a
    `MoveClassification` (str, Enum). `==` still matches, but `str()` gives
    "MoveClassification.BLUNDER": the coachable rule lower-cased that and
    never saw an error, so every worker-written row stored coachable=False
    (Milestone 1, defect 1: 170 of 190 cohort error rows), and takeaways read
    "MoveClassification.MISTAKE-ed". Mongo stores the enum's value, so a
    re-run from stored data looked correct and hid it.
    """
    label = mv.get("evaluation")
    if label is not None and not type(label) is str and hasattr(label, "value"):
        return {**mv, "evaluation": label.value}
    return mv


def is_users_move(mv: Dict[str, Any], user_color: str) -> bool:
    """True unless the move is flagged as the opponent's or its board says the
    other side was to move.

    257 Play-with-Coach analyses (written April-September 2026) list both
    sides' moves in move_evaluations with no is_opponent_move flag, so every
    opponent move was stored as the child's. The side to move in fen_before is
    the only marker there. Measured 2026-11-10: it agrees with the flag on all
    505,097 flagged moves in production.
    """
    if mv.get("is_opponent_move"):
        return False
    fen = mv.get("fen_before")
    if isinstance(fen, str):
        parts = fen.split()
        if len(parts) > 1 and parts[1] in ("w", "b"):
            return (parts[1] == "w") == (user_color == "white")
    return True


def derive_observations_for_game(
    stockfish_analysis: Dict[str, Any],
    game_id: str,
    user_id: str,
    user_color: str = "white",
    decryption_v5_data: Optional[List[Dict[str, Any]]] = None,
    derived_at: Optional[datetime] = None,
    pgn: Optional[str] = None,
    opening_deviation: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """Returns a list of observation dicts (one per user move) for a single game.

    v2: reads BOTH stockfish_analysis.move_evaluations (user moves) AND
    stockfish_analysis.opponent_move_evaluations (opponent moves). Pairs
    them by move_number to derive opponent_previous context. When
    user_color=white, the "previous opponent move" for user's move N is
    opponent's move N-1. When user_color=black, opponent's move N came
    BEFORE user's move N.
    """
    derived_at = derived_at or datetime.now(timezone.utc)
    all_rows = [_plain_label(m) for m in (stockfish_analysis.get("move_evaluations") or [])]
    moves = [m for m in all_rows if is_users_move(m, user_color)]
    # Play-with-Coach analyses keep BOTH sides in move_evaluations and have no
    # opponent_move_evaluations. Reading the opponent only from that list left
    # every coach game with no opponent_previous, so threat and punish flags
    # were all false: unmeasured, read as failure (Milestone 1, 1A defect 4).
    opp_moves = ([_plain_label(m) for m in (stockfish_analysis.get("opponent_move_evaluations") or [])]
                 or [m for m in all_rows if not is_users_move(m, user_color)])

    # v9: parse PGN clocks once per game
    clocks: List[Optional[float]] = []
    increment: int = 0
    if pgn:
        try:
            from services.pgn_clock_parser import (
                parse_clocks_from_pgn, parse_increment_from_pgn,
            )
            clocks = parse_clocks_from_pgn(pgn)
            increment = parse_increment_from_pgn(pgn)
        except Exception:
            clocks = []
            increment = 0
    # This player's own pace for this game: the median time they spent on their
    # own moves. Computed once here, and over the USER's moves only -- the
    # clock list interleaves both players, so a median over all of it would
    # measure the pair, not the person.
    game_pace_seconds: Optional[float] = None
    if clocks:
        from services.pgn_clock_parser import (
            halfmove_index as _hidx, time_spent_at_halfmove as _spent,
        )
        own_seconds = []
        for _mv in moves:
            if _mv.get("is_opponent_move"):
                continue
            _t = _spent(clocks, _hidx(_mv.get("move_number") or 0, user_color),
                        increment)
            if isinstance(_t, (int, float)):
                own_seconds.append(_t)
        if own_seconds:
            game_pace_seconds = statistics.median(own_seconds)

    # Index opponent moves by move_number for O(1) lookup
    opp_by_mn: Dict[int, Dict[str, Any]] = {}
    for om in opp_moves:
        mn = om.get("move_number")
        if isinstance(mn, int):
            opp_by_mn[mn] = om
    v5_by_mn = _index_v5_by_move_number(decryption_v5_data)

    obs_list: List[Dict[str, Any]] = []
    for mv in moves:
        if mv.get("is_opponent_move"):
            continue  # defensive — move_evaluations should already be user-only

        # Look up opponent's PREVIOUS move (the one they just played before the user)
        mn = mv.get("move_number") or 0
        if user_color == "white":
            # White plays move N first, then black plays move N. Opponent's previous = move N-1.
            opp_previous_mn = mn - 1
        else:
            # Black is user. White plays move N first, THEN black plays move N.
            # Opponent's previous = same move_number.
            opp_previous_mn = mn
        prev = opp_by_mn.get(opp_previous_mn) if opp_previous_mn > 0 else None
        opponent_previous = _build_opponent_previous(prev)

        # Opponent's NEXT move (the one AFTER the user's move) — needed for
        # piece_safety subtype detection (did they capture our just-moved piece?)
        if user_color == "white":
            opp_next_mn = mn  # white plays N, then black plays N → opp N is next
        else:
            opp_next_mn = mn + 1  # black plays N, then white plays N+1 → opp N+1 is next
        opp_next = opp_by_mn.get(opp_next_mn)

        # v5 enrichment if available (concept_applied, shape_pattern_id, etc.)
        v5_entry = v5_by_mn.get(mv.get("move_number"))
        concept_used = None
        tactical_pattern_executed = None
        if v5_entry and mv.get("evaluation") in ("best", "excellent", "good", "brilliant"):
            ca = v5_entry.get("concept_applied")
            if ca and ca != "None":
                concept_used = ca
            sp = v5_entry.get("shape_pattern_id")
            if sp and sp != "None":
                tactical_pattern_executed = sp

        missed_pattern = None
        missed_free_piece = False
        if mv.get("evaluation") in ("blunder", "mistake"):
            cg = mv.get("cognitive_gap")
            if cg and cg != "none":
                missed_pattern = cg
            if v5_entry:
                sp = v5_entry.get("shape_pattern_id")
                if sp == "free_piece":
                    missed_free_piece = True

        # Subtype + severity classification.
        # piece_safety uses the historical in-file classifier (board-verified).
        # All other 8 tags dispatch to services.cognitive_gap_subtypes.
        subtype: Optional[str] = None
        severity: Optional[str] = None
        if missed_pattern == "piece_safety":
            subtype = _classify_piece_safety_subtype(mv, opponent_previous, opp_next)
            if subtype is None:
                # King move — this isn't a piece_safety event. Reclassify.
                missed_pattern = "king_safety"
            else:
                severity = _classify_piece_safety_severity(subtype, mv, opp_next)

        if missed_pattern and subtype is None:
            # v8: king_safety events that are ENDGAME KING MOVES get rerouted
            # to endgame_technique. A king walking around in a rook endgame
            # is endgame technique, not middlegame king safety.
            if missed_pattern == "king_safety":
                try:
                    from services.cognitive_gap_subtypes import should_reroute_king_safety_to_endgame
                    if should_reroute_king_safety_to_endgame(mv):
                        missed_pattern = "endgame_technique"
                except Exception:
                    pass

            # v10: king_safety events where the MOVE actually hangs a piece
            # (board-verified attackers > defenders on destination) get
            # rerouted to piece_safety. This fixes Shobhit-style
            # "d6 tagged king_safety just because opp has pieces near king"
            # when the real mistake is losing the pawn on d6.
            if missed_pattern == "king_safety":
                try:
                    import chess as _chess
                    _fen = mv.get("fen_before")
                    _uci = mv.get("move_uci")
                    if _fen and _uci and len(_uci) >= 4:
                        _b = _chess.Board(_fen)
                        _mv2 = _chess.Move.from_uci(_uci)
                        _piece = _b.piece_at(_mv2.from_square)
                        if _piece and _piece.piece_type != _chess.KING:
                            _b.push(_mv2)
                            _dest = _mv2.to_square
                            _opp_col = _b.turn
                            _n_att = len(list(_b.attackers(_opp_col, _dest)))
                            _n_def = len(list(_b.attackers(not _opp_col, _dest)))
                            if _n_att > _n_def:
                                missed_pattern = "piece_safety"
                                # Re-run the piece_safety classifier now
                                subtype = _classify_piece_safety_subtype(mv, opponent_previous, opp_next)
                                if subtype is not None:
                                    severity = _classify_piece_safety_severity(subtype, mv, opp_next)
                except Exception:
                    pass

            # Dispatch to the multi-tag classifier
            try:
                from services.cognitive_gap_subtypes import classify as _classify_gap
                # Game-level facts the per-move view cannot see. Today that is
                # only the stored opening deviation, which is what lets the
                # opening claim name the book move instead of guessing from
                # board geometry.
                subtype, severity = _classify_gap(
                    missed_pattern, mv, opponent_previous, opp_next,
                    context={"opening_deviation": opening_deviation},
                )
            except Exception:
                subtype, severity = (None, None)

        # Milestone 1, defect 8: three ways, as 1C reported it.
        #   responded = the threat is gone on the board;
        #   ignored   = the threat is still there AND the move was not good
        #               enough (_is_good_enough);
        #   neither   = the threat is still there but the move was fine: the
        #               player chose something better (16 Dec: an engine-best
        #               Rxd7 that leaves a pawn en prise must not be told it
        #               ignored a threat). Unjudgeable (None) sets neither.
        # aggregate_user_signals' threat_response_rate counts only the first
        # two, so "neither" stays out of the rate.
        _met = (_threat_met(prev, mv)
                if opponent_previous is not None and opponent_previous["created_threat"]
                else None)
        responded_to_threat = _met is True
        ignored_opponent_threat = _met is False and not _is_good_enough(mv)
        # Judged by the same bar as responded_to_threat above: _is_good_enough,
        # which accepts "good" and requires the move to have cost under 50cp.
        # These two used to demand best/excellent/brilliant, so a good move that
        # took the material but was not the engine's first choice counted as
        # failing to punish. Measured over 6,651 events: one in thirteen was a
        # move the engine was essentially fine with, and the player was told
        # they let the chance go. Same shape as the other bugs found on
        # 2026-09-24 -- the opponent's error was tested, the player's failure
        # was assumed.
        punished_opponent_blunder = (
            opponent_previous is not None
            and opponent_previous["blundered"]
            and _is_good_enough(mv)
        )
        missed_opponent_blunder = (
            opponent_previous is not None
            and opponent_previous["blundered"]
            and not _is_good_enough(mv)
        )
        # RETROSPECTIVE ONLY. Legitimate as a description of what
        # happened; never a skill measure and never a slice.
        #
        # Measured 2026-12-02 on 120 prod games, 3,661 own moves: this
        # fires on 19 (0.52%), and 16 of those 19 carry
        # critical_reason="turning_point" -- the eval-swing>=120 trigger.
        # So it is NOT the cp_loss tautology (it cannot be: it requires
        # evaluation=="best", which excludes that trigger). It reads
        # closer to "his move produced a large favourable swing and was
        # the best move" -- which is a different circularity, because a
        # move that produces a large favourable swing is likely to BE
        # the best move. That probably explains the r=+0.50 correlation
        # with rating recorded earlier: part real skill in sharp
        # positions, part the swing defining its own answer.
        #
        # The remaining 3 of 19 are a DATA CONTRADICTION: critical_reason
        # ="tactical_error" means cp_loss>=100 or evaluation in
        # (blunder, mistake), which cannot hold while evaluation=="best".
        # Something upstream disagrees with itself on those rows.
        #
        # Per the 2026-12-02 rulings, outcome-derived facts may describe
        # the past but may not condition a claim about the decision that
        # produced them, so this key is listed in
        # RETROSPECTIVE_OBSERVATION_KEYS below and a test asserts no
        # pre-move consumer reads it.
        #
        # 2026-12-16 (Milestone 1, defect 3): the MOMENT is now judged
        # before the move, so the praise no longer picks its own sample.
        # `is_critical` read the outcome (an eval swing his own move made).
        # A moment is critical here only for a reason he could see on the
        # board before he moved, each one an existing fact of this file:
        # the opponent's last move was a blunder, or the board holds a
        # proved tactic (tactic_opportunity, board-only). "The opponent made
        # a threat" is NOT enough: on the Milestone 1 cohort it is true
        # before 4,434 of 16,071 moves, so it does not mark a sharp moment.
        # "Found the best" is still the engine's verdict on his move; that
        # half is the thing being described, not the slice.
        tactic_opportunity = _tactic_opportunity_for(mv, prev)
        critical_before_move = bool(
            (opponent_previous is not None and opponent_previous["blundered"])
            or any((v or {}).get("eligible")
                   for v in (tactic_opportunity or {}).values())
        )
        found_best_in_critical = (
            critical_before_move
            and mv.get("evaluation") == "best"
        )

        from services.destination_safety_detector import (
            derive_destination_safety_exact,
        )
        destination_safety_exact = derive_destination_safety_exact(mv)
        if destination_safety_exact.get("fires"):
            missed_pattern = "piece_safety"
            subtype = "destination_safety_exact"
            severity = "critical"

        development_decision = _development_decision(mv, user_color)
        # Computed once per move: the register verdict and the three was_*
        # fields all need it, and it walks the legal moves.
        _ff = _forcing_facts_of(mv)
        # THE ONE WIRING. Every detector registered on the bus runs here,
        # so adding a detector is a registration rather than a trip
        # through this file. queen_fork sat correct and uncalled for ten
        # weeks because nobody edited a dict; this is the dict.
        _bus = _run_detector_bus(mv, prev)

        obs = {
            "user_id": user_id,
            "game_id": game_id,
            "move_number": mv.get("move_number"),
            "ply": (mv.get("move_number") or 0) * 2 - (0 if user_color == "white" else 1),
            "color": user_color,
            "derived_at": derived_at,
            "schema_version": SCHEMA_VERSION,
            "deriver_identity": current_deriver_identity(),

            # Position context
            "fen_before": mv.get("fen_before"),
            "phase": _classify_phase(mv.get("move_number") or 0),
            "was_critical_moment": bool(mv.get("is_critical")),

            # The positional CONDITION of the player's position after this
            # move -- doubled pawns, loose pieces, bishop quality, centre,
            # space, mobility. Every one of these was already being computed
            # somewhere to write a caption and then discarded; across 528,786
            # stored rows not one carried a positional fact, which is the
            # whole reason `positional_sense` reads 60.0 for every player.
            #
            # Stored per move, not per game, so it can be cut by `phase`
            # above. Aggregate positional numbers are confounded by phase mix
            # -- mobility and space differ naturally between an opening and
            # an endgame -- and per-move storage is what makes that
            # separable later.
            "positional": _positional_state(mv, user_color),

            # Opponent's previous move
            "opponent_previous": opponent_previous,

            # v29: what this move changed on the board -- a line it opened, a
            # piece left loose or still loose, a defender removed.
            "position_changes": _position_changes(mv),

            # The user's move (raw)
            "move_san": mv.get("move"),
            "move_uci": mv.get("move_uci"),
            "execution_quality": mv.get("evaluation"),
            "cp_loss": mv.get("cp_loss") or 0,
            "eval_before": mv.get("eval_before"),
            "eval_after": mv.get("eval_after"),
            # From the board, not the cct_* flags: those are joined onto
            # the wrong move (see _forcing_facts) and were measured wrong
            # 46.5% / 14.8% / 36.6% of the time on 2026-11-30. This file
            # already treated them as unreliable at _san_indicates_capture
            # while emitting them verbatim here -- two answers in one file.
            "was_forcing": bool((_ff or {}).get("played_forcing")),
            "was_check": bool((_ff or {}).get("played_check")),
            "was_capture": bool((_ff or {}).get("played_capture")),
            "was_castle": (mv.get("move") or "") in ("O-O", "O-O-O", "0-0", "0-0-0"),

            # Tactics this move missed, found or allowed, proved on the board
            # (v21). Each: motif, kind, move, at_ply (0 = this move), facts.
            "tactic_tags": _tactic_tags_for(mv),

            # Positive observations
            "concept_used": concept_used,
            "tactical_pattern_executed": tactical_pattern_executed,
            "responded_to_threat": responded_to_threat,
            "punished_opponent_blunder": punished_opponent_blunder,
            "found_best_in_critical": found_best_in_critical,
            # "applied" / "missed" / None from concept:coached_development, so
            # a player's development habit can be read without re-running the
            # detector. Consumers must let a piece-safety or tactic label on
            # the same row own a "missed" (the engine's developing move is
            # often also the move that saves the piece).
            "development_decision": development_decision,

            # Gap observations
            "missed_pattern": missed_pattern,
            "subtype": subtype,           # e.g., simple_hang / threat_ignored / tactical_seq_loss / small_slip
            "severity": severity,         # minor / moderate / critical (base + contextual promotion)
            "missed_free_piece": missed_free_piece,
            "ignored_opponent_threat": ignored_opponent_threat,
            "missed_opponent_blunder": missed_opponent_blunder,

            # Decision style
            "decision_register": _classify_register(mv, _ff),

            # Every bus-registered detector's verdict for this move.
            # Three keys, never collapsed: what fired, what could not run
            # and why, and what raised. An abstention that reads as "no
            # finding" makes every player look flawless.
            "detectors": _bus,

            # PIC comparable decision. Exact nested version is mandatory for
            # proof queries; schemas <16 are never eligible for PIC evidence.
            "piece_safety_decision": _derive_d_live_fact(mv),
            # Plan-authorized exact fact. This is additive; D_live remains for
            # historic measurement compatibility until its rollout concludes.
            "destination_safety_exact": destination_safety_exact,
            # v22: the opportunity side. Carries quality_id + eligible + fires
            # per motif -- the shape the drill gate and the peer-rate bars
            # already read. Only motifs whose proof needs nothing but the
            # position are in here; fork, pin and skewer walk their payoff
            # along the engine's line and stay out until they have a
            # board-only proof of their own.
            "tactic_opportunity": tactic_opportunity,
        }

        # v9: time management signals from PGN clocks
        time_spent = None
        time_left = None
        time_flag = None
        time_flag_severity = None
        if clocks:
            from services.pgn_clock_parser import (
                halfmove_index, time_spent_at_halfmove, time_left_at_halfmove,
            )
            hidx = halfmove_index(mv.get("move_number") or 0, user_color)
            time_spent = time_spent_at_halfmove(clocks, hidx, increment)
            time_left = time_left_at_halfmove(clocks, hidx)
            time_flag = _classify_time_flag(
                mv, time_spent, time_left, user_color=user_color,
                game_pace_seconds=game_pace_seconds,
            )
            time_flag_severity = _time_flag_severity(time_flag, mv)
        obs["time_spent_seconds"] = time_spent
        obs["time_left_seconds"] = time_left
        obs["time_flag"] = time_flag
        obs["time_flag_severity"] = time_flag_severity

        obs["coaching_takeaway"] = _generate_coaching_takeaway(obs)
        obs_list.append(obs)

    return obs_list


# ---------------- Aggregation helpers (for downstream consumers) ---------

def aggregate_user_signals(observations: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Roll up per-user-aggregate signals from a list of that user's observations.

    Designed to replace what player_profile.top_weaknesses does — but with
    POSITIVE signals too. Pure function; caller decides how to use it.
    """
    if not observations:
        return {}

    total = len(observations)
    out: Dict[str, Any] = {
        "total_user_moves": total,
        "phases": {"opening": 0, "middlegame": 0, "endgame": 0},
        "execution_dist": {},
        "critical_moments": 0,
        "found_best_in_critical": 0,
        "responded_to_threat": 0,
        "ignored_opponent_threat": 0,
        "punished_opponent_blunder": 0,
        "missed_opponent_blunder": 0,
        "missed_pattern_counts": {},
        "pattern_subtype_severity": {},
        "concept_used_counts": {},
        "tactical_pattern_executed_counts": {},
        "decision_register_counts": {},
        # v9: time-management signals rolled up per user
        "time_flag_counts": {},                # {flag_name: count}
        "time_flag_severity": {},              # {flag_name: {severity: count}}
        "time_spent_on_critical_moments": [],  # list of seconds; picker computes avg
        "n_critical_with_time_data": 0,
        "n_moves_with_time_data": 0,
    }
    for o in observations:
        out["phases"][o.get("phase", "middlegame")] = out["phases"].get(o.get("phase", "middlegame"), 0) + 1
        ev = o.get("execution_quality") or "unknown"
        out["execution_dist"][ev] = out["execution_dist"].get(ev, 0) + 1
        if o.get("was_critical_moment"):
            out["critical_moments"] += 1
            if o.get("found_best_in_critical"):
                out["found_best_in_critical"] += 1
        for k in ("responded_to_threat", "ignored_opponent_threat",
                  "punished_opponent_blunder", "missed_opponent_blunder"):
            if o.get(k):
                out[k] += 1
        if o.get("missed_pattern"):
            mp = o["missed_pattern"]
            out["missed_pattern_counts"][mp] = out["missed_pattern_counts"].get(mp, 0) + 1
            st = o.get("subtype")
            sv = o.get("severity")
            if st and sv:
                bucket = out["pattern_subtype_severity"].setdefault(mp, {}).setdefault(st, {})
                bucket[sv] = bucket.get(sv, 0) + 1
        if o.get("concept_used"):
            cu = o["concept_used"]
            out["concept_used_counts"][cu] = out["concept_used_counts"].get(cu, 0) + 1
        if o.get("tactical_pattern_executed"):
            tp = o["tactical_pattern_executed"]
            out["tactical_pattern_executed_counts"][tp] = out["tactical_pattern_executed_counts"].get(tp, 0) + 1
        if o.get("decision_register"):
            dr = o["decision_register"]
            out["decision_register_counts"][dr] = out["decision_register_counts"].get(dr, 0) + 1

        # v9: time management
        if o.get("time_spent_seconds") is not None:
            out["n_moves_with_time_data"] += 1
            if o.get("was_critical_moment"):
                out["time_spent_on_critical_moments"].append(o["time_spent_seconds"])
                out["n_critical_with_time_data"] += 1
        tf = o.get("time_flag")
        if tf:
            out["time_flag_counts"][tf] = out["time_flag_counts"].get(tf, 0) + 1
            tsev = o.get("time_flag_severity")
            if tsev:
                bucket = out["time_flag_severity"].setdefault(tf, {})
                bucket[tsev] = bucket.get(tsev, 0) + 1

    # Useful derived rates
    threats_total = out["responded_to_threat"] + out["ignored_opponent_threat"]
    if threats_total > 0:
        out["threat_response_rate"] = round(out["responded_to_threat"] / threats_total, 3)
    blunder_punish_total = out["punished_opponent_blunder"] + out["missed_opponent_blunder"]
    if blunder_punish_total > 0:
        out["blunder_punish_rate"] = round(out["punished_opponent_blunder"] / blunder_punish_total, 3)
    if out["critical_moments"] > 0:
        out["critical_find_rate"] = round(out["found_best_in_critical"] / out["critical_moments"], 3)

    # v9: derived time metrics
    if out["time_spent_on_critical_moments"]:
        tc = out["time_spent_on_critical_moments"]
        out["avg_time_on_critical_moment"] = round(sum(tc) / len(tc), 1)
        n_fast = sum(1 for t in tc if t < 10)
        out["pct_critical_played_fast"] = round(n_fast / len(tc), 3)
    # Drop the raw list from the returned aggregate (was a working buffer)
    del out["time_spent_on_critical_moments"]

    return out
