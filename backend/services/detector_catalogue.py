"""Every canonical detector, registered against the bus.

Importing this module is what makes a detector exist as far as the
pipeline is concerned. `python -m services.detector_bus` prints what is
registered, and scripts/audit_registered_vs_catalogue.py compares that
list against the 523 rows, so a detector can no longer be written and
left dark the way queen_fork was for ten weeks.

ONE ROW, ONE REGISTRATION, ONE ALGORITHM. Where several catalogue rows
are the same question asked of the same object -- the twelve named mate
shapes, the four basic mating techniques -- they share one implementation
and differ only in the configuration registered here.

Each registration names what it NEEDS. A detector that wants multi-PV or
a tablebase is skipped, with a reason, in a process that has neither;
everything else still runs.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

import chess

from services.detector_bus import DetectorSpec, MoveContext, register
from services.forced_mate import forced_mate_in, mate_opportunity
from services.mate_patterns import MATE_PATTERNS, classify_mate
from services.mating_technique import basic_mate_kind, technique_of_move

# --------------------------------------------------------------------------
# Checkmate patterns: twelve shapes, one classifier.
#
# A shape detector fires on a MOVE in two ways, and they are different
# findings, so both are reported rather than collapsed:
#   delivered  -- the move played gave this mate
#   available  -- this mate was on the board and the move played missed it
# --------------------------------------------------------------------------

_PATTERN_ROWS = {
    "CG-09-05": ("Back-rank mate", "back_rank_mate"),
    "CG-09-06": ("Smothered mate", "smothered_mate"),
    "CG-09-07": ("Ladder mate", "ladder_mate"),
    "CG-09-08": ("Arabian mate", "arabian_mate"),
    "CG-09-09": ("Anastasia's mate", "anastasia_mate"),
    "CG-09-10": ("Boden's mate", "boden_mate"),
    "CG-09-11": ("Epaulette mate", "epaulette_mate"),
    "CG-09-12": ("Hook mate", "hook_mate"),
    "CG-09-13": ("Dovetail mate", "dovetail_mate"),
    "CG-09-14": ("Swallow's tail mate", "swallows_tail_mate"),
    "CG-09-18": ("Queen and bishop battery", "double_bishop_mate"),
    "CG-09-21": ("Rook and knight mate", "kill_box_mate"),
}


def _mate_shape_detector(pattern_id: str):
    """Build the detector for one named shape."""

    def run(ctx: MoveContext) -> Optional[Dict[str, Any]]:
        after = ctx.after_board
        if after.is_checkmate() and pattern_id in classify_mate(after):
            return {"outcome": "delivered", "shape": pattern_id,
                    "move": ctx.move.uci(),
                    "english": MATE_PATTERNS[pattern_id]}
        # was this shape available and passed over?
        for cand in ctx.legal_moves:
            if cand == ctx.move:
                continue
            probe = ctx.board.copy(stack=False)
            probe.push(cand)
            if probe.is_checkmate() and pattern_id in classify_mate(probe):
                return {"outcome": "missed", "shape": pattern_id,
                        "move": ctx.move.uci(), "best_move": cand.uci(),
                        "english": MATE_PATTERNS[pattern_id]}
        return None

    return run


for _did, (_name, _pat) in _PATTERN_ROWS.items():
    register(DetectorSpec(
        detector_id=_did,
        name=_name,
        quality_id="shape:%s" % _pat,
        fn=_mate_shape_detector(_pat),
        needs=frozenset({"after_board", "legal_moves"}),
    ))


# --------------------------------------------------------------------------
# Forced mate by depth, and the three behaviours around it.
# --------------------------------------------------------------------------

def _mate_in_n(n: int):
    def run(ctx: MoveContext) -> Optional[Dict[str, Any]]:
        depth = forced_mate_in(ctx.board, max_moves=n)
        if depth != n:
            return None
        out = mate_opportunity(ctx.board, ctx.move, max_moves=n)
        return {"mate_in": n, "took": out["took_mate"],
                "best_move": out["best_mating_move"],
                "move": ctx.move.uci()}
    return run


register(DetectorSpec("CG-09-01", "Mate in one", "shape:mate_in_one",
                      _mate_in_n(1)))
register(DetectorSpec("CG-09-02", "Mate in two", "shape:mate_in_two",
                      _mate_in_n(2)))


# --------------------------------------------------------------------------
# EXISTING AUTHORISED IDS THESE ROWS SHOULD EVENTUALLY ADAPT TO.
#
# The gate already authorises three claims of exactly the kind registered
# below, each earned by a DIFFERENT implementation:
#
#   gap:missed_tactic:missed_mate      plan    4,563 fires, 4,563 board-
#                                              verified, 0 false labels,
#                                              produced by
#                                              services/missed_mate_detector.py
#   gap:missed_tactic:mate_in_one      shadow  the chance side, exact
#   gap:king_safety:allowed_mate_exact shadow  replayed to a real
#                                              board.is_checkmate()
#
# The ids below deliberately do NOT reuse those. A quality_id carries the
# evidence for the implementation that earned it, and the gate grades by
# id: pointing this code at `gap:missed_tactic:missed_mate` would let it
# inherit a plan grade bought by other code. The right move is to adapt
# these rows ONTO the existing implementations, and keep the engine-free
# search here as the fallback for positions with no stored analysis --
# which is what it is actually for.
# --------------------------------------------------------------------------


def _missed_forced_mate(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    out = mate_opportunity(ctx.board, ctx.move, max_moves=2)
    if not out["missed_mate"]:
        return None
    return {"mate_in": out["mate_in"], "best_move": out["best_mating_move"],
            "move": ctx.move.uci()}


def _allowed_forced_mate(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    out = mate_opportunity(ctx.board, ctx.move, max_moves=2)
    if not out["allowed_mate"]:
        return None
    return {"opponent_mate_in": out["allowed_mate_in"],
            "move": ctx.move.uci()}


def _lost_mating_opportunity(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    """Narrower than a missed mate: he HAD it and his move both gave it up
    and handed the opponent something. The two outcomes are separate keys
    in mate_opportunity precisely so this row can require both."""
    out = mate_opportunity(ctx.board, ctx.move, max_moves=2)
    if not (out["missed_mate"] and out["allowed_mate"]):
        return None
    return {"mate_in": out["mate_in"],
            "opponent_mate_in": out["allowed_mate_in"],
            "best_move": out["best_mating_move"], "move": ctx.move.uci()}


register(DetectorSpec("CG-09-27", "Missed forced mate",
                      "shape:missed_forced_mate", _missed_forced_mate))
register(DetectorSpec("CG-09-28", "Allowed forced mate",
                      "shape:allowed_forced_mate", _allowed_forced_mate))
register(DetectorSpec("CG-09-29", "Loss of existing mating opportunity",
                      "shape:lost_mating_opportunity", _lost_mating_opportunity))


# --------------------------------------------------------------------------
# Basic mating technique: four endings, adjudicated by tablebase.
# --------------------------------------------------------------------------

_TECHNIQUE_ROWS = {
    "CG-09-22": ("King and queen mate", "king_and_queen_mate"),
    "CG-09-23": ("King and rook mate", "king_and_rook_mate"),
    "CG-09-24": ("Two-bishop mate", "two_bishop_mate"),
    "CG-09-25": ("Bishop and knight mate", "bishop_and_knight_mate"),
}


def _technique_detector(kind: str):
    def run(ctx: MoveContext) -> Optional[Dict[str, Any]]:
        if basic_mate_kind(ctx.board) != kind:
            return None
        out = technique_of_move(ctx.board, ctx.move, ctx.tb)
        if out is None or out.get("abstained"):
            return None
        return {"kind": kind, "still_winning": out.get("still_winning"),
                "progress": out.get("progress"),
                "threw_the_win": out.get("threw_the_win"),
                "dtz_before": out.get("dtz_before"),
                "dtz_after": out.get("dtz_after"),
                "move": ctx.move.uci()}
    return run


for _did, (_name, _kind) in _TECHNIQUE_ROWS.items():
    register(DetectorSpec(
        detector_id=_did, name=_name,
        quality_id="concept:endgame_%s" % _kind,
        fn=_technique_detector(_kind),
        needs=frozenset({"tablebase"}),
    ))


def _inefficient_mating_technique(ctx: MoveContext) -> Optional[Dict]:
    """A basic mate held but not advanced. Drift, not a blunder."""
    if basic_mate_kind(ctx.board) is None:
        return None
    out = technique_of_move(ctx.board, ctx.move, ctx.tb)
    if out is None or out.get("abstained"):
        return None
    if out.get("still_winning") and out.get("progress") is False:
        return {"kind": out["kind"], "dtz_before": out.get("dtz_before"),
                "dtz_after": out.get("dtz_after"), "move": ctx.move.uci()}
    return None


register(DetectorSpec("CG-09-30", "Inefficient mating technique",
                      "concept:endgame_inefficient_mating",
                      _inefficient_mating_technique,
                      needs=frozenset({"tablebase"})))


# --------------------------------------------------------------------------
# Risk-taking and playing personality: sixteen rows, one choice mechanism.
#
# Each row reads an AXIS of the same record: given at least two equally
# sound moves, which character did he pick? A single move is never a
# personality; the rate over many such choices is, and that belongs to the
# conditioned-rate engine. So these fire as observations that carry the
# choice, and say so.
# --------------------------------------------------------------------------

from services.style_choice import choice_for                    # noqa: E402

_STYLE_ROWS = {
    "CG-06-01": ("Natural aggressiveness", "creates_threat", True),
    "CG-06-02": ("Natural defensiveness", "creates_threat", False),
    "CG-06-05": ("Speculative sacrifice tendency", "gives_material", True),
    "CG-06-06": ("Material attachment", "gives_material", False),
    "CG-06-07": ("Pawn-grabbing tendency", "is_pawn_grab", True),
    "CG-06-08": ("Exchange preference", "is_even_trade", True),
    "CG-06-10": ("Tactical preference", "is_forcing", True),
    "CG-06-11": ("Positional preference", "is_quiet", True),
    "CG-06-12": ("Complexity preference", "keeps_tension", True),
    "CG-06-13": ("Simplification preference", "simplifies", True),
    "CG-06-15": ("Initiative preference", "creates_threat", True),
}


def _style_detector(axis: str, want: bool):
    def run(ctx: MoveContext) -> Optional[Dict[str, Any]]:
        choice = choice_for(ctx.board, ctx.move, ctx.multipv)
        if not choice.had_choice:
            return None
        picked = choice.chose(axis)
        if picked is None or picked is not want:
            return None
        return {
            "axis": axis,
            "picked": picked,
            "sound_alternatives": choice.n_sound,
            "move": ctx.move.uci(),
            # stated on every fire, because a single move is not a style
            "claim": "one choice, not a personality: the rate over many "
                     "such choices is the finding",
        }
    return run


for _did, (_name, _axis, _want) in _STYLE_ROWS.items():
    register(DetectorSpec(
        detector_id=_did, name=_name,
        quality_id="behaviour:style_%s_%s" % (_axis, "yes" if _want else "no"),
        fn=_style_detector(_axis, _want),
        needs=frozenset({"multipv"}),
    ))


# Rows served by code that already exists. Imported last so a duplicate
# id between a new algorithm and an adapter fails loudly at import.
from services import detector_adapters  # noqa: E402,F401
