"""
Focus Area Badges — surface a per-move badge in the game-review caption
that names which coaching topic(s) this mistake fits under.

Consumes move_observations (schema v9) which already carries:
  - missed_pattern      (piece_safety / king_safety / missed_tactic / ...)
  - subtype             (simple_hang / ignored_king_attack / missed_fork / ...)
  - time_flag           (impulsive_critical / time_pressure_blunder / ...)
  - severity            (minor / moderate / critical)

Each move can carry ≥1 badge — a fast mistake that also weakens the king
gets BOTH a time badge AND a king_safety badge.

Feeds the review page (frontend/src/components/GameDecryptionV5.jsx).
"""
from typing import Any, Dict, List, Optional


# (emoji, short label, subtype short) per topic
_TOPIC_BADGE = {
    "piece_safety":       ("🎯", "Piece safety",       "piece safety"),
    "king_safety":        ("👑", "King safety",        "king safety"),
    "missed_tactic":      ("⚔",  "Tactic",             "tactic"),
    "tactical_oversight": ("👁", "Tactical oversight", "oversight"),
    "calculation_depth":  ("🧮", "Calculation",        "calculation"),
    "piece_activity":     ("🏃", "Piece activity",     "activity"),
    "opening_knowledge":  "\U0001F4D6 Opening",  # book emoji
    "endgame_technique":  ("♚", "Endgame",             "endgame"),
    "pawn_structure":     ("♟", "Structure",           "structure"),
}
# fix the tuple — Python string above was accidental; use tuple
_TOPIC_BADGE["opening_knowledge"] = ("📖", "Opening", "opening")


_TIME_BADGE = {
    "snap_decision":         ("⏱", "Moved fast",             "played fast for you"),
    # legacy key, for rows written before 2026-09-26. Its own wording said
    # "impulse" on an absolute 3-second rule, and 14.6% of those moves were
    # actually at or slower than the player's own pace.
    "impulsive_critical":    ("⏱", "Moved fast",             "played fast"),
    "time_pressure_blunder": ("⏱", "Low on time",            "under 30s left"),
    "slow_paralysis":        ("⏱", "Long think",             "burned clock"),
}


_SUBTYPE_SHORT = {
    "simple_hang":              "hung piece",
    "threat_ignored":           "ignored threat",
    "tactical_seq_loss":        "seq. miscalc",
    "quiet_blunder":            "quiet blunder",
    "small_slip":               "small slip",
    "ignored_king_attack":      "ignored king attack",
    "weakened_shelter":         "weakened shelter",
    "king_in_center":           "king in center",
    "king_walked_into_attack":  "king ran into attack",
    # Mohit 2026-10-05: "It is missed mate not missed skewer." Without a
    # label here the badge would fall back to the topic short ("missed
    # tactic"), which is how a mate reads as a lesser pattern.
    "missed_mate":              "missed mate",
    "missed_fork":              "missed fork",
    "missed_pin":               "missed pin",
    "missed_skewer":            "missed skewer",
    "missed_discovered_attack": "missed discovered attack",
    "missed_generic_tactic":    "missed tactic",
    "ignored_forcing_threat":   "ignored forcing threat",
    "overlooked_immediate_reply": "overlooked reply",
    "generic_oversight":        "tactical oversight",
    "shallow_horizon_2ply":     "2-ply blindspot",
    "broken_forcing_sequence":  "broken sequence",
    "generic_calc_gap":         "calculation gap",
    "queen_out_early":          "queen out early",
    "piece_parked_on_start":    "parked piece",
    "retreated_a_developed_piece": "piece came back",
    "tempo_wasted_by_repeat":   "piece came back",
    "early_flank_pawn_move":    "early side pawn",
    "passive_king_in_endgame":  "passive king",
    "passed_pawn_ignored":      "ignored passed pawn",
    "generic_endgame_slip":     "endgame slip",
    "isolated_pawn_created":    "isolated pawn",
    "doubled_pawn_created":     "doubled pawn",
    "backward_pawn_created":    "backward pawn",
    "generic_structure_slip":   "structural slip",
}


_LOW_SIGNAL_SUBTYPES = {
    "unverified_hint",
    "small_slip",
    "generic_oversight",
    "generic_calc_gap",
    "generic_endgame_slip",
    "generic_structure_slip",
    "missed_generic_tactic",
}


def _build_topic_badge(
    missed_pattern: str, subtype: Optional[str], severity: Optional[str],
    cp_loss: Optional[float],
) -> Optional[Dict[str, Any]]:
    """Badge for the cognitive-gap topic classification. Fires only when
    we have real specific signal.

    Silence when ANY of:
      - subtype is a soft / generic bucket (no specific pattern detected)
      - subtype is None AND severity is None/minor AND cp_loss < 200
        (the analyzer gave a topic but no verified detail — don't invent one)
    """
    if not missed_pattern:
        return None
    entry = _TOPIC_BADGE.get(missed_pattern)
    if not entry:
        return None
    # Generic / soft-labeled subtypes: suppress unless severity is critical
    # or the loss is huge (e.g., missed_generic_tactic on a mate-blunder is
    # still coaching-relevant even though the subtype label is bland).
    if subtype in _LOW_SIGNAL_SUBTYPES:
        if not (severity == "critical" or (cp_loss or 0) >= 400):
            return None
    # No specific subtype: only badge if we have BOTH real severity AND
    # meaningful cp_loss. Without either signal, the analyzer's top-level
    # tag alone isn't enough — could be a "fine" move that got flagged
    # (Parth G1 mv46 Bd4 caption: "fine, you're still winning").
    if subtype is None:
        sev_ok = severity in ("moderate", "critical")
        cp_big = (cp_loss or 0) >= 300
        if not (sev_ok and cp_big):
            return None
    emoji, label, short = entry
    subtype_short = _SUBTYPE_SHORT.get(subtype) if subtype else None
    return {
        "emoji": emoji,
        "label": label,
        "subtype_short": subtype_short or short,
        "topic_key": missed_pattern,
        "subtype_key": subtype,
        "kind": "topic",
    }


def _checked_time_flag(row: Dict[str, Any]) -> Optional[str]:
    """The stored flag, unless the move's own clock says otherwise.

    "Time — pressure" was decided from the clock AFTER the move, so a long
    think that used the clock up carries it too. Nothing stored is changed:
    the check is made when the tag is shown. An unknown clock shows no tag.
    """
    flag = row.get("time_flag")
    if flag != "time_pressure_blunder":
        return flag
    from services.move_clock import was_short_of_time
    if was_short_of_time(row):
        return flag
    from services.move_observation_deriver import SLOW_THINK_SECONDS
    spent = row.get("time_spent_seconds")
    if isinstance(spent, (int, float)) and spent > SLOW_THINK_SECONDS:
        return "slow_paralysis"
    return None


def _build_time_badge(time_flag: Optional[str], time_spent: Optional[float]) -> Optional[Dict[str, Any]]:
    """Badge for the time-management classification. None if no flag."""
    if not time_flag:
        return None
    entry = _TIME_BADGE.get(time_flag)
    if not entry:
        return None
    emoji, label, short = entry
    if time_spent is not None:
        subtype_short = f"{round(time_spent, 1)}s"
    else:
        subtype_short = short
    return {
        "emoji": emoji,
        "label": label,
        "subtype_short": subtype_short,
        "topic_key": "time_management",
        "subtype_key": time_flag,
        "kind": "time",
    }


async def get_badges_for_game(db, game_id: str, user_id: str) -> Dict[int, List[Dict[str, Any]]]:
    """Return {move_number: [badge, ...]} for the given game.

    Only includes moves where the classifier has real signal. Moves with
    no missed_pattern AND no time_flag return no badges (silent).
    """
    out: Dict[int, List[Dict[str, Any]]] = {}
    async for o in db.move_observations.find(
        {"game_id": game_id, "user_id": user_id},
        {"move_number": 1, "missed_pattern": 1, "subtype": 1,
         "time_flag": 1, "time_spent_seconds": 1, "time_left_seconds": 1,
         "cp_loss": 1,
         "severity": 1, "deriver_identity.dependencies.cognitive_gap_subtypes": 1},
    ):
        from services.cognitive_gap_subtypes import without_unbacked_king_labels

        o = without_unbacked_king_labels([o])[0]
        mn = o.get("move_number")
        if mn is None:
            continue
        badges: List[Dict[str, Any]] = []
        # Topic badge (from missed_pattern + subtype + severity + cp_loss)
        b_topic = _build_topic_badge(
            o.get("missed_pattern"), o.get("subtype"),
            o.get("severity"), o.get("cp_loss"),
        )
        if b_topic:
            b_topic["cp_loss"] = o.get("cp_loss")
            b_topic["severity"] = o.get("severity")
            badges.append(b_topic)
        # Time badge (from time_flag)
        b_time = _build_time_badge(_checked_time_flag(o), o.get("time_spent_seconds"))
        if b_time:
            b_time["cp_loss"] = o.get("cp_loss")
            b_time["severity"] = o.get("severity")
            badges.append(b_time)
        if badges:
            out[mn] = badges
    return out
