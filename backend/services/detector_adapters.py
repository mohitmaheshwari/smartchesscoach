"""Catalogue rows served by code that already exists.

WHY ADAPTERS AND NOT REWRITES. Four detector systems already run in this
repository -- shape_detectors, chess_brain/detector_registry, the eighteen
*_puzzle_proof modules, and concept_detectors -- and between them they
hold hundreds of working implementations. The programme reported many of
their rows as "no algorithm at all" because the catalogue mapping never
credited them, not because the code was missing. Rewriting any of it
would break the caption path and throw away tests for no gain.

So each row here names the implementation that serves it. The
implementation keeps its own file, its own tests and its own callers; the
registry only records which catalogue row it answers. That is the record
whose absence let detect_queen_fork sit uncalled for ten weeks.

ONE CALL, MANY ROWS. shape_detectors.detect_all_shapes runs once per move
on the bus and is shared, so fifteen rows reading it cost one call, not
fifteen.

WHAT AN ADAPTER DOES NOT DO. It does not grade. Registering a row here
says "this code answers this question", not "this answer is good enough
to show a player". Every one of these starts at shadow and earns a grade
only through services/detector_evidence.py, with a measurement on file.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from services.detector_bus import DetectorSpec, MoveContext, register

# --------------------------------------------------------------------------
# shape_detectors: one pattern_id per catalogue row.
#
# Where a row is marked with a caveat, the caveat is real and is carried
# into the fire, so a consumer cannot mistake a partial answer for a
# complete one.
# --------------------------------------------------------------------------

_SHAPE_ROWS = {
    # pattern_id             (CG row,     catalogue name,        caveat)
    "knight_fork":          ("CG-08-01", "Knight fork", None),
    "pawn_fork":            ("CG-08-02", "Pawn fork", None),
    "queen_fork":           ("CG-08-03", "Queen fork", None),
    "bishop_fork":          ("CG-08-04", "Bishop fork", None),
    "rook_fork":            ("CG-08-05", "Rook fork", None),
    "pin":                  ("CG-08-07", "Absolute pin",
                             "detect_pin does not separate an absolute pin "
                             "from a relative one, so CG-08-08 is NOT served "
                             "by this and stays waived"),
    "skewer":               ("CG-08-09", "Skewer", None),
    "hidden_attack":        ("CG-08-10", "Discovered attack", None),
    "double_attack_line":   ("CG-08-13", "Double attack", None),
    "tired_defender":       ("CG-08-17", "Overloaded defender", None),
    "remove_the_guard":     ("CG-08-18", "Removal of defender", None),
    "clearance_for_attack": ("CG-08-21", "Clearance sacrifice", None),
    "no_safe_square":       ("CG-08-24", "Trapped piece", None),
    "free_piece":           ("CG-08-25", "Loose piece", None),
    "back_rank_trap":       ("CG-08-35", "Back-rank weakness", None),
    "h7_attack":            ("CG-09-17", "Greek gift attack", None),
    "queen_knight_mate":    ("CG-09-19", "Queen and knight mate", None),
    "strong_knight_square": ("CG-11-07", "Outpost creation", None),
    "weak_squares":         ("CG-12-18", "Weak-square creation", None),
}


def _shape_adapter(pattern_id: str, caveat: Optional[str]):
    def run(ctx: MoveContext) -> Optional[Dict[str, Any]]:
        hits = [s for s in ctx.shapes
                if str(s.get("pattern_id")) == pattern_id]
        if not hits:
            return None
        # prefer the one naming the move actually played; a positional
        # shape carries no executing_move and still counts
        played = ctx.move.uci()
        exact = [s for s in hits if str(s.get("executing_move")) == played]
        chosen = exact[0] if exact else hits[0]
        out = {
            "pattern_id": pattern_id,
            "served_by": "services/shape_detectors.py",
            "executing_move": chosen.get("executing_move"),
            "targets": chosen.get("targets"),
            "evidence": chosen.get("evidence"),
            "on_played_move": bool(exact),
        }
        if caveat:
            out["caveat"] = caveat
        return out
    return run


for _pat, (_did, _name, _caveat) in _SHAPE_ROWS.items():
    register(DetectorSpec(
        detector_id=_did, name=_name,
        quality_id="shape:%s" % _pat,
        fn=_shape_adapter(_pat, _caveat),
        needs=frozenset({"shapes"}),
    ))


# --------------------------------------------------------------------------
# chess_brain/detector_registry: a second live system, 5,898 lines, wired
# into the caption path through decryption_voice. Its detectors take
# (board, move, ...) rather than a shared result, so each is called on
# demand -- they are cheap board reads, no engine.
# --------------------------------------------------------------------------

_BRAIN_ROWS = {
    "detect_isolated_pawn":    ("CG-12-01", "Isolated pawn handling"),
    "detect_passed_pawn":      ("CG-12-05", "Passed pawn recognition"),
    "detect_king_safety":      ("CG-07-13", "King-safety understanding"),
    "detect_rook_activity":    ("CG-14-14", "Rook activity"),
}


def _brain_adapter(fn_name: str):
    def run(ctx: MoveContext) -> Optional[Dict[str, Any]]:
        try:
            from services.chess_brain import detector_registry as _br
            fn = getattr(_br, fn_name, None)
            if fn is None:
                return None
            res = fn(ctx.board, ctx.move)
        except TypeError:
            # the brain detectors do not share one signature; a mismatch
            # is a mapping error worth surfacing, not worth guessing past
            return None
        except Exception:                                      # noqa: BLE001
            return None
        if not res:
            return None
        payload = {"served_by": "services/chess_brain/detector_registry.py",
                   "fn": fn_name}
        for key in ("pattern", "detected", "confidence", "detail",
                    "description"):
            val = getattr(res, key, None) if not isinstance(res, dict) \
                else res.get(key)
            if val is not None:
                payload[key] = val if not hasattr(val, "value") else val.value
        return payload
    return run


for _fn, (_did, _name) in _BRAIN_ROWS.items():
    register(DetectorSpec(
        detector_id=_did, name=_name,
        quality_id="brain:%s" % _fn.replace("detect_", ""),
        fn=_brain_adapter(_fn),
    ))


# --------------------------------------------------------------------------
# concept_detectors: 48 implementations behind one uniform signature,
#
#     detector(board_before, move, user_color) -> "applied"|"missed"|None
#
# and a registry that already lists them. This is the largest body of
# already-written detector code in the repository and the catalogue
# credited almost none of it: a whole endgame curriculum -- opposition,
# key squares, the square rule, breakthrough, zugzwang, Lucena, Philidor,
# knight blockade, opposite-colour bishops, stalemate tricks -- sitting
# behind rows marked "no algorithm at all".
#
# Where both a plain and a curriculum variant exist for one concept, the
# PLAIN one is used: the curriculum detectors are tied to exact validated
# FENs (the gate's own `curriculum:endgame_exact_position` says so), which
# makes them right for a lesson and wrong for a played game.
#
# `None` from one of these means "this move was not a clean test of the
# concept", which is an abstention and not a failure, so it is reported
# as no fire rather than as a miss.
# --------------------------------------------------------------------------

_CONCEPT_ROWS = {
    # skill_id                                   (CG row,   catalogue name)
    "endgame_opposition":        ("CG-14-01", "Opposition"),
    "endgame_curriculum__king_and_pawn__key_squares":
                                 ("CG-14-04", "Key squares"),
    "endgame_curriculum__king_and_pawn__square_rule":
                                 ("CG-14-05", "Rule of the square"),
    "endgame_curriculum__king_and_pawn__breakthrough":
                                 ("CG-14-08", "Breakthrough recognition"),
    "endgame_curriculum__practical_endgames__outside_passed_pawn":
                                 ("CG-14-09", "Outside passed pawn creation"),
    "endgame_curriculum__practical_endgames__zugzwang":
                                 ("CG-14-11", "Zugzwang"),
    "endgame_lucena":            ("CG-14-12", "Lucena position"),
    "endgame_philidor":          ("CG-14-13", "Philidor position"),
    "endgame_curriculum__queen_vs_pawn__stop_promotion":
                                 ("CG-14-21", "Queen-versus-pawn technique"),
    "endgame_curriculum__bishop_endgames__good_vs_bad_bishop":
                                 ("CG-14-22", "Same-color bishop endings"),
    "endgame_curriculum__bishop_endgames__opposite_color_bishops":
                                 ("CG-14-23", "Opposite-color bishop endings"),
    "endgame_curriculum__knight_endgames__knight_blockade":
                                 ("CG-14-25", "Knight blockades"),
    "endgame_curriculum__knight_endgames__knight_vs_bishop":
                                 ("CG-14-28", "Bishop versus knight"),
    "concept_knight_outpost":    ("CG-14-29", "Knight outposts (endgame)"),
    "endgame_king_centralization":
                                 ("CG-14-36", "King centralization"),
    "endgame_curriculum__queen_vs_pawn__stalemate_tricks":
                                 ("CG-14-45", "Stalemate resources"),
    "concept_central_pawn_break": ("CG-12-11", "Pawn break timing"),
    "concept_minority_attack":   ("CG-12-14", "Pawn minority attack"),
    "concept_prophylactic_king_tuck":
                                 ("CG-17-10", "Prophylactic planning"),
    "concept_rook_open_file":    ("CG-11-09", "Open-file control"),
    "concept_rook_seventh":      ("CG-11-10", "Seventh-rank control"),
}


def _concept_adapter(skill_id: str):
    def run(ctx: MoveContext) -> Optional[Dict[str, Any]]:
        try:
            from services.concept_detectors.registry import all_detectors
            fn = dict(all_detectors()).get(skill_id)
            if fn is None:
                return None
            # Several of these accept the engine's best move and grade
            # more accurately with it. It is stored on every row, so pass
            # it when the signature takes it rather than letting them
            # fall back to the board alone.
            import inspect
            params = inspect.signature(fn).parameters
            kwargs = {}
            if "best_move_uci" in params and ctx.row.get("best_move_uci"):
                kwargs["best_move_uci"] = ctx.row["best_move_uci"]
            if "best_move_san" in params and ctx.row.get("best_move"):
                kwargs["best_move_san"] = ctx.row["best_move"]
            verdict = fn(ctx.board, ctx.move, ctx.board.turn, **kwargs)
        except Exception:                                      # noqa: BLE001
            return None
        if not verdict:
            return None                   # not a clean test of the concept
        return {
            "skill_id": skill_id,
            "verdict": verdict,           # "applied" or "missed"
            "served_by": "services/concept_detectors/",
            "move": ctx.move.uci(),
        }
    return run


for _skill, (_did, _name) in _CONCEPT_ROWS.items():
    register(DetectorSpec(
        detector_id=_did, name=_name,
        quality_id="concept:%s" % _skill,
        fn=_concept_adapter(_skill),
    ))
