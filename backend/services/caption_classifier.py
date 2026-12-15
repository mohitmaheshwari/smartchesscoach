"""Shared classifier — auto-loads every caption variant from
backend/data/captions/*.json, converts each template to a regex, and
classifies move-record captions by (file, variant, tier).

Used by:
  - backend/scripts/caption_coverage_v5.py (CLI audit)
  - backend/routes/caption_authoring.py (web UI audit endpoint)

Single source of truth for the regex tier mapping. When you author a
new variant in a JSON file, the classifier picks it up automatically
on next reload — no Python edit needed.

Tier definitions (Mohit-locked):
  HIGH — names a specific tactical/strategic concept (mate-in-N,
         piece-win, opening name, trap name, clearance-for-attack,
         king-pawn weakness, named tactic like pin/skewer/fork).
  MID  — concrete chess observation but not named (threats, captures,
         castling, check, opening pawn pushes, "engine's pick" praise).
  LOW  — generic fallback prose that should be improved (e.g.
         'wins material in the resulting line', 'Opponent's strongest
         reply: X', basic_mistake severity-only).
  NONE — no variant matched the caption (bare severity from R12 with
         no why-clause) or no caption at all (R_FALLBACK silence).
"""
from __future__ import annotations

import json
import logging
import os
import re
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


CAPTIONS_DIR = os.path.join(
    os.path.dirname(__file__), "..", "data", "captions",
)

# Files in CAPTIONS_DIR that are NOT rule template files (have no
# `variants` block, or are metadata).
_SKIP_FILES = {"promotion_ladder.json", "caption_config.json"}


def _classify_tier(variant_key: str, file_name: str) -> str:
    """Tier classification per (variant, file).

    Edit here when the tier philosophy shifts. The mapping below is a
    one-time judgement on each rule's pedagogical value:
      - Tactical names (mate, forks, pins, skewers, clearance, missed
        piece) → HIGH
      - Named opening / trap / shape / principle promotions → HIGH
      - Structural observations (check, capture, castling, central
        pawn, threat) → MID
      - Generic fallbacks (wins material in resulting line, Opponent's
        strongest reply, basic_mistake severity-only) → LOW
    """
    # HIGH — explicit named tactics + strategic-decline framing +
    # board-state coach-voice (Mohit 2026-05-21: board-state describer
    # produces coordinated multi-fact teachings; each bs_* template is
    # a verifiable geometric observation in user-facing language).
    high_keys = {
        "why_user_missed_trap_punishment",
        "why_user_missed_mate",
        "why_user_missed_piece",
        "why_user_missed_clearance_attack",
        "why_user_missed_clearance_then_check",
        "why_user_missed_attack_with_tempo",
        "why_user_missed_attack_with_tempo_full",
        "why_user_missed_queen_fork",
        "why_user_missed_queen_capture_with_check",
        "why_user_missed_endgame_pawn_grab",
        "why_user_missed_endgame_pawn_attack",
        "why_user_un_developing",
        "why_user_defensive_pawn_push",
        "why_user_missed_knight_outpost",
        "why_user_missed_stop_opp_pawn",
        "why_user_missed_active_defense",
        "why_user_missed_same_piece_better_square",
        "why_user_missed_discovered_vacating_check",
        "why_user_knight_on_rim",
        "why_user_missed_pawn_kicks_piece",
        "why_user_missed_king_pawn_pressure",
        "why_user_position_already_losing",
        "why_user_position_already_losing_since_known",
        "why_user_curriculum_deviation",
        "why_user_blocks_pawn_supports",
        "why_user_blocks_pawn",
        "why_user_board_state",
        "bs_isolated_attacker",
        "bs_worst_placed_piece",
        "bs_development_gap",
        "bs_pieces_on_back_rank",
        "bs_king_shield_broken",
        "bs_king_attackers",
        "bs_central_control_gap",
        "bs_open_file_owned_by_opp",
        "bs_queen_alone_active",
        "bs_connected_rooks_only_opp",
        "bs_passive_pieces_count",
    }
    if variant_key in high_keys:
        return "HIGH"

    # HIGH pair-overrides — when a file's variant key marks a
    # board-state path, classify HIGH even if the file's default
    # entries are LOW (R_PROMOTED_basic_mistake.json default stays
    # LOW; with_board_state becomes HIGH).
    high_pairs = {
        ("R_PROMOTED_basic_mistake.json", "with_board_state"),
        ("R_PROMOTED_basic_mistake.json", "with_blocked_pawn"),
        ("R_PROMOTED_basic_mistake.json", "with_blocked_pawn_supports"),
        ("R_PROMOTED_basic_mistake.json", "with_curriculum_deviation"),
        # v83 (2026-05-25): lost-defender lead paired with better-move
        # why_clause. Tells WHY the played move was wrong (you removed
        # the defender) AND why the better move was better — both halves
        # in one caption, matching Mohit's 1200-voice ask.
        ("R12_blunder.json", "user_with_best_em_dash_with_lead"),
        ("R12_blunder.json", "user_with_best_and_why_with_lead"),
        ("R12_blunder.json", "user_with_best_with_lead_only"),
    }

    # MID pair-overrides — position-eval reframings are contextually
    # accurate but not "specific tactical/strategic content." Mid-tier
    # gives them the right place: more valuable than bare engine-speak
    # (LOW), less than a named tactic / curriculum teaching (HIGH).
    mid_pairs = {
        ("R_PROMOTED_basic_mistake.json", "with_winning_position"),
        ("R_PROMOTED_basic_mistake.json", "with_losing_position"),
        ("R_PROMOTED_basic_mistake.json", "with_losing_position_mistake"),
        ("R12_blunder.json", "user_winning_position"),
        ("R12_blunder.json", "user_losing_position"),
        ("R12_blunder.json", "user_losing_position_mistake"),
    }
    if (file_name, variant_key) in mid_pairs:
        return "MID"
    if (file_name, variant_key) in high_pairs:
        return "HIGH"

    # HIGH files — every variant is a named teaching surface
    high_files = {
        "R01_mate.json",                   # named mate scenarios
        "R02_multi_target_attack.json",    # forks
        "R03_aligned_pieces.json",         # pin / skewer / xray
        "R04_discovered_attack.json",      # discovered
        "R05_check_extra.json",            # check + tactic
        "R_PROMOTED_opening.json",         # named opening teaching
        "R_PROMOTED_opening_intro.json",   # opening idea / main-line theory.
                                           # v87 (2026-05-25): Mohit on m3 Nc3
                                           # in Scandinavian — "this is one of
                                           # the most played moves at the top
                                           # level, that gives them teaching
                                           # about theory and things to
                                           # remember." Opening curriculum
                                           # knowledge IS teaching for a 1200,
                                           # not narration. Promoted from
                                           # MID-by-default.
        "R_PROMOTED_trap_setup.json",      # named trap
        "R_PROMOTED_trap_defense.json",
        "R_PROMOTED_shape.json",           # named shape pattern
        "R_PROMOTED_principle.json",       # named principle
    }
    if file_name in high_files:
        return "HIGH"

    # LOW — known generic fallbacks (engine-speak / no specific
    # content surfaced even though a rule fired).
    # v94 (2026-05-25) — Tier B Q2: why_user_missed_material and
    # why_user_reply variants REMOVED from R12_blunder.json entirely.
    # The bare R12 "user_with_best" fallback ("X is a mistake. Y was
    # better.") with no why-clause now classifies as LOW so authoring
    # attention can prioritise grounded why-clauses over silence.
    low_pairs = {
        ("R_PROMOTED_basic_mistake.json", "default"),
        # v76 (2026-05-23) — Mohit + Parth: bare opp severity (no
        # why-clause) is LOW. "Opponent's Rg7 is a serious mistake."
        # tells the user nothing about WHY. Parth flagged this 3
        # times (m18 Rg7, m23 Nf7, m18 Rg7 again) — they were
        # invisible to the LOW review pile because the variant was
        # classified MID-by-default. Surfacing them as LOW now so
        # they bubble up for authoring attention.
        ("R12_blunder.json", "opp"),
        # v94 — user_with_best (no why_clause) was firing as MID-by-
        # default; promoting to LOW so the audit can find the moves
        # that lost their why-clause when v94 dropped the engine-speak
        # fallbacks. These are the moves we COULD add concrete
        # detectors for.
        ("R12_blunder.json", "user_with_best"),
    }
    if (file_name, variant_key) in low_pairs:
        return "LOW"

    # MID by default — structural observations (threats, captures,
    # castling, check, central-pawn, forced-best, good-move, etc.).
    return "MID"


_SAN_RE = r"[A-Za-z][A-Za-z0-9+#=x\-]*"
_SQUARE_RE = r"[a-h][1-8]"
_PIECE_RE = r"(?:pawn|knight|bishop|rook|queen|king)"
_INT_RE = r"\d+"

# Map placeholder name → tighter regex so we don't over-match. Tighter
# placeholders make variant matching far more accurate than the
# permissive ".+?" wildcard.
_PLACEHOLDER_REGEX = {
    # SAN moves
    "played_san": _SAN_RE,
    "move_san": _SAN_RE,
    "best_move_san": _SAN_RE,
    "best_move": _SAN_RE,
    "opp_reply_san": _SAN_RE,
    "user_best_reply_san": _SAN_RE,
    "capturing_move": _SAN_RE,
    "mating_move": _SAN_RE,

    # Squares
    "target_square": _SQUARE_RE,
    "from_square": _SQUARE_RE,
    "front_square": _SQUARE_RE,
    "rear_square": _SQUARE_RE,
    "square": _SQUARE_RE,
    "t0_square": _SQUARE_RE,
    "t1_square": _SQUARE_RE,
    "missed_tactic_target_square": _SQUARE_RE,
    "missed_clearance_attack_square": _SQUARE_RE,
    "shape_pattern_target_square": _SQUARE_RE,

    # Piece types
    "piece_type": _PIECE_RE,
    "moving_piece_type": _PIECE_RE,
    "front_piece_type": _PIECE_RE,
    "rear_piece_type": _PIECE_RE,
    "captured_piece_type": _PIECE_RE,
    "target_piece_type": _PIECE_RE,
    "t0_piece_type": _PIECE_RE,
    "t1_piece_type": _PIECE_RE,
    "discovered_attacker_piece_type": _PIECE_RE,
    "missed_tactic_target_piece": _PIECE_RE,
    "missed_clearance_attacker_piece": _PIECE_RE,

    # Integers
    "ply": _INT_RE,
    "pawn_swing": _INT_RE,
    "missed_tactic_ply": _INT_RE,

    # Severity phrase — known options only
    "severity_phrase": r"is a (?:major blunder|serious mistake|mistake)",

    # Why-clause — itself a clause, can be any prose
    "why_clause": r".+?",
}


def _template_to_regex(template: str) -> Optional["re.Pattern"]:
    """Convert a JSON template string with {placeholders} into a regex
    that matches a rendered caption.

    Tighter than the naive ".+?" approach — uses field-specific regex
    for known placeholders (SAN moves, squares, piece types, integers,
    severity_phrase). Unknown placeholders default to a moderately
    permissive `.+?`."""
    if not template:
        return None
    parts = re.split(r"(\{[a-zA-Z_]\w*\})", template)
    out: List[str] = []
    for p in parts:
        if p.startswith("{") and p.endswith("}"):
            key = p[1:-1]
            out.append(_PLACEHOLDER_REGEX.get(key, r".+?"))
        else:
            out.append(re.escape(p))
    pat = "^" + "".join(out) + "$"
    try:
        return re.compile(pat, re.IGNORECASE | re.DOTALL)
    except re.error as exc:
        logger.warning(f"[classifier] failed to compile regex from {template!r}: {exc}")
        return None


class CaptionClassifier:
    """Loads variant templates from backend/data/captions/*.json and
    classifies caption strings. Cached on first build; call .reload()
    to pick up JSON edits."""

    def __init__(self):
        self.entries: List[Dict[str, Any]] = []
        self.by_file: Dict[str, List[Dict[str, Any]]] = {}
        self._loaded = False

    def _build(self) -> None:
        entries: List[Dict[str, Any]] = []
        by_file: Dict[str, List[Dict[str, Any]]] = {}
        if not os.path.isdir(CAPTIONS_DIR):
            self.entries = []
            self.by_file = {}
            self._loaded = True
            return
        for fname in sorted(os.listdir(CAPTIONS_DIR)):
            if not fname.endswith(".json") or fname in _SKIP_FILES:
                continue
            path = os.path.join(CAPTIONS_DIR, fname)
            try:
                with open(path, "r", encoding="utf-8") as fp:
                    data = json.load(fp)
            except Exception as exc:
                logger.warning(f"[classifier] couldn't load {fname}: {exc}")
                continue
            variants = data.get("variants") or {}
            for variant_key, template in variants.items():
                if not isinstance(template, str) or not template:
                    continue
                # Why-clause variants in R12 are sub-sentences appended
                # to a main variant — they don't appear as standalone
                # captions, so we look for them as substrings, not as
                # full caption matches. bs_* variants are individual
                # sentences joined inside the board_state_clause — also
                # substring-matched so each carries its own tier.
                is_substring = (
                    variant_key.startswith("why_")
                    or variant_key.startswith("bs_")
                )
                regex = _template_to_regex(template)
                if regex is None:
                    continue
                # For substring matching, also build a non-anchored regex.
                # Skip templates that are pure single-placeholder
                # passthrough (e.g. why_user_board_state = "{x}") — those
                # match every non-empty string and would swallow
                # every caption.
                sub_regex = None
                if is_substring:
                    sub_pat = regex.pattern[1:-1]  # strip ^ $
                    # Skip pure-placeholder passthrough templates like
                    # "{x}" → regex `.+?` — those match every string
                    # and would swallow every caption.
                    if sub_pat in (".+?", ".+", "(.+?)", "(.+)"):
                        sub_regex = None
                    else:
                        try:
                            sub_regex = re.compile(sub_pat, re.IGNORECASE | re.DOTALL)
                        except re.error:
                            sub_regex = None
                entry = {
                    "file": fname,
                    "variant_key": variant_key,
                    "template": template,
                    "tier": _classify_tier(variant_key, fname),
                    "regex": regex,
                    "sub_regex": sub_regex,
                    "is_substring": is_substring,
                    "json_path": f"{fname} → variants.{variant_key}",
                }
                entries.append(entry)
                by_file.setdefault(fname, []).append(entry)
        self.entries = entries
        self.by_file = by_file
        self._loaded = True
        logger.info(
            f"[classifier] loaded {len(entries)} variants from {len(by_file)} files"
        )

    def _ensure_loaded(self):
        if not self._loaded:
            self._build()

    def reload(self):
        self._loaded = False
        self._build()

    def classify(self, caption: str, rule_name: str = "") -> Dict[str, Any]:
        """Return classification for a caption string.

        `rule_name` (when provided) is the move record's rule_name
        field — e.g. 'R12_blunder', 'R09_king_safety', or compound
        like 'R_FALLBACK_no_trigger_fired→R_PROMOTED_opening:italian_game'.
        We use it to ROUTE to the right file before matching variants
        within that file. Without rule_name, fall back to text-only
        classification (less accurate — identical-structure templates
        clash, e.g. R12 user_with_best vs R_PROMOTED_basic_mistake).

        Returns {tier, file, variant_key, json_path}.
        """
        self._ensure_loaded()
        if not caption:
            return {
                "tier": "NONE", "file": None, "variant_key": "empty",
                "json_path": None,
            }

        # Always try why-clause substrings first — these are the
        # high-value tactical signals appended to R12 captions.
        for e in self.entries:
            if not e["is_substring"] or e["sub_regex"] is None:
                continue
            if e["sub_regex"].search(caption):
                return {
                    "tier": e["tier"], "file": e["file"],
                    "variant_key": e["variant_key"],
                    "json_path": e["json_path"],
                }

        target_file = _file_from_rule_name(rule_name) if rule_name else None

        # If we know which file produced this caption, search ONLY
        # within that file. Avoids identical-structure templates from
        # other files (R_PROMOTED_basic_mistake vs R12 user_with_best,
        # R_PROMOTED_shape vs R_PROMOTED_opening) wrongly matching.
        if target_file:
            scoped = [
                e for e in self.entries
                if not e["is_substring"] and e["file"] == target_file
            ]
            scoped.sort(key=lambda e: -len(e["template"]))
            for e in scoped:
                if e["regex"].search(caption):
                    return {
                        "tier": e["tier"], "file": e["file"],
                        "variant_key": e["variant_key"],
                        "json_path": e["json_path"],
                    }

        # No rule_name (or its file had no match) — fall back to
        # scanning all variants longest-first.
        all_full = [e for e in self.entries if not e["is_substring"]]
        all_full.sort(key=lambda e: -len(e["template"]))
        for e in all_full:
            if e["regex"].search(caption):
                return {
                    "tier": e["tier"], "file": e["file"],
                    "variant_key": e["variant_key"],
                    "json_path": e["json_path"],
                }

        # No system template matched. Rather than NONE (which would hide the
        # tier of free-text captions like the R_TIER never-silence fallbacks),
        # fall back to the content-based tier. Single source: one classifier,
        # template-match first, content second. Empty caption already returned
        # NONE above, so this only fires on real non-template prose.
        ft = self.classify_freetext(caption)
        return {
            "tier": ft["tier"], "file": None,
            "variant_key": f"freetext:{ft['signal']}",
            "json_path": None,
        }

    def classify_freetext(self, caption: str) -> Dict[str, Any]:
        """Tier a FREE-TEXT caption (e.g. Claude gold) into the SAME locked
        HIGH/MID/LOW/NONE vocabulary as `classify()`.

        `classify()` regex-matches the SYSTEM's own template variants, so it
        returns NONE for any caption that isn't system-generated. Gold and
        other free prose need a content-based path. This is that path — it
        does NOT introduce a new label set; it reuses the Mohit-locked tier
        semantics (see `_classify_tier`):
          HIGH — names a specific tactic/strategy/opening/trap, or a named
                 move-correction ("Better was Nf3 …").
          MID  — concrete chess content: a SAN move, a named square, or a
                 directive/observation verb (take/push/trade/attacks/threatens).
          LOW  — generic praise/acknowledgement with no concrete content
                 ("good", "fine", "solid", "keep developing").
          NONE — empty.

        Returns {tier, signal} where signal names the matched cue. Teaching =
        {HIGH, MID}; routine = {LOW, NONE} — but the cut is the caller's to make.
        """
        text = (caption or "").strip()
        if not text:
            return {"tier": "NONE", "signal": "empty"}
        low = text.lower()

        # HIGH — named concept
        if _HIGH_NAMED_RE.search(text):
            return {"tier": "HIGH", "signal": "named_concept"}
        if _OPENING_NAME_RE.search(text):
            return {"tier": "HIGH", "signal": "opening_name"}
        # named move-correction: "better was/stronger was/should have ... <SAN>"
        if _CORRECTION_RE.search(low) and _SAN_RE.search(text):
            return {"tier": "HIGH", "signal": "named_correction"}

        # MID — concrete (a SAN move, a named square, or a concrete verb)
        if _SAN_RE.search(text):
            return {"tier": "MID", "signal": "san_move"}
        if _SQUARE_RE.search(text):
            return {"tier": "MID", "signal": "named_square"}
        if _CONCRETE_VERB_RE.search(low):
            return {"tier": "MID", "signal": "concrete_verb"}

        # LOW — generic praise/ack with no concrete hook
        return {"tier": "LOW", "signal": "generic"}


# ── Free-text tier cues (reuse the locked tier semantics, content-based) ──
# SAN move token: Nf3, Qxd5, O-O(-O), exd5, Rg6+, a4, Kxe2, e8=Q …
_SAN_RE = re.compile(
    r"(?<![A-Za-z])(?:O-O(?:-O)?|[KQRBN]?[a-h]?[1-8]?x?[a-h][1-8](?:=[QRBN])?)[+#]?(?![A-Za-z])"
)
# Bare square reference: "the e5 pawn", "on f7" — must be a real square, not "e4" inside a SAN
_SQUARE_RE = re.compile(r"(?<![A-Za-z0-9])[a-h][1-8](?![A-Za-z0-9])")
_HIGH_NAMED_RE = re.compile(
    # named tactics
    r"\b(fork|forks|forked|pin|pins|pinned|skewer|skewers|skewered|"
    r"discovered|double attack|decoy|deflect\w*|overload\w*|"
    r"mate|checkmate|stalemate|sacrifice|sacrific\w*|sac\b|"
    r"trapped|traps the|the trap|"
    # win a named piece
    r"wins? (?:the|a|an|your|his|her|black'?s|white'?s)\s+\w*\s*"
    r"(?:queen|rook|bishop|knight|piece))\b",
    re.IGNORECASE,
)
# opening/trap NAMES (proper-noun + opening-family suffix), not the bare verbs
_OPENING_NAME_RE = re.compile(
    r"\b[A-Z][A-Za-z'-]+(?:\s+[A-Z][A-Za-z'-]+)?\s+"
    r"(Defense|Defence|Gambit|Opening|Attack|Game|System|Variation|Sicilian|Italian)\b"
)
_CORRECTION_RE = re.compile(
    r"\b(better was|better is|stronger was|stronger is|should have|"
    r"instead of|the engine (?:likes|prefers|liked|preferred)|"
    r"a touch more|even sharper)\b"
)
_CONCRETE_VERB_RE = re.compile(
    r"\b(take|takes|grab|grabs|capture|captures|trade|trades|push\w*|"
    r"bring\w*|attack\w*|threaten\w*|hit|hits|guard\w*|defend\w*|"
    r"win\w* back|recapture\w*|castle\w*|pin\w*|chase\w*|"
    r"snap\w* off|drop\w*|undefended|hanging)\b"
)


def _file_from_rule_name(rule_name: str) -> Optional[str]:
    """Map a move record's rule_name → the JSON file that produced
    the caption. Compound rule_names like
    'R_FALLBACK_no_trigger_fired→R_PROMOTED_opening:italian_game'
    use the promotion (post-arrow) part."""
    if not rule_name:
        return None
    # Compound — split on the arrow, use the right-hand side
    if "→" in rule_name:
        promo = rule_name.split("→", 1)[1]
        # Promotion patterns: "R_PROMOTED_<kind>:<id>" or just "R_PROMOTED_<kind>"
        promo_prefix = promo.split(":", 1)[0].strip()
        promo_map = {
            "R_PROMOTED_opening":        "R_PROMOTED_opening.json",
            "R_PROMOTED_opening_intro":  "R_PROMOTED_opening_intro.json",
            "R_PROMOTED_trap":           "R_PROMOTED_trap_setup.json",
            "R_PROMOTED_trap_defense":   "R_PROMOTED_trap_defense.json",
            "R_PROMOTED_shape":          "R_PROMOTED_shape.json",
            "R_PROMOTED_principle":      "R_PROMOTED_principle.json",
            "R_PROMOTED_basic_mistake":  "R_PROMOTED_basic_mistake.json",
        }
        return promo_map.get(promo_prefix)

    # Plain R-rule
    rule_map = {
        "R01_mate":                 "R01_mate.json",
        "R02_multi_target_attack":  "R02_multi_target_attack.json",
        "R03_aligned_pieces":       "R03_aligned_pieces.json",
        "R04_discovered_attack":    "R04_discovered_attack.json",
        "R05_check_extra":          "R05_check_extra.json",
        "R06_check_plain":          "R06_check_plain.json",
        "R07_forced_recapture":     "R07_forced_recapture.json",
        "R08_material":             "R08_material.json",
        "R09_king_safety":          "R09_king_safety.json",
        "R10_threat":               "R10_threat.json",
        "R11_development":          None,  # silent, no JSON variant
        "R12_blunder":              "R12_blunder.json",
        "R13_opening_central_pawn": "R13_opening_central_pawn.json",
        "R14_forced_best":          "R14_forced_best.json",
        "R15_good_move":            "R15_good_move.json",
    }
    return rule_map.get(rule_name.strip())


# Module-level singleton
classifier = CaptionClassifier()
