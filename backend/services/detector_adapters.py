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
    # CG-08-09 MOVED 2026-12-01. detect_skewer reads a skewer STANDING
    # on the board and never names the move that made it. Measured on
    # 400 puzzles Lichess labels `skewer`: it raised a shape on 7.5% of
    # them and named the played move on 0.0%, while
    # aligned_tactic_puzzle_proof.verify_created_alignment -- which
    # takes the move as an argument and so is attributed by
    # construction -- proved 64.8%. opportunity_gate says why in its own
    # docstring: a created alignment is "invisible to the shape
    # detectors". The row now reads the prover; see _ALIGNMENT_ROWS.
    #
    # CG-08-07 stays here on the same measurement running the other way:
    # the static detector gets 51.0% of 400 `pin` puzzles against the
    # prover's 24.8%, because a pin puzzle is usually about exploiting a
    # pin that already stands rather than making one.
    "hidden_attack":        ("CG-08-10", "Discovered attack", None),
    "double_attack_line":   ("CG-08-13", "Double attack", None),
    "tired_defender":       ("CG-08-17", "Overloaded defender", None),
    "remove_the_guard":     ("CG-08-18", "Removal of defender", None),
    # CG-08-21 MOVED 2026-12-01 to its own adapter below.
    # detect_clearance_for_attack needs the board to carry the played
    # move so it can pop it and see which line opened. The shared
    # `shapes` list is built from ctx.board, whose stack is empty in
    # production, so the pop raised and the row returned nothing on
    # every decision it has ever seen. Measured on three labelled
    # `clearance` puzzles: one shape with the stack, zero without it.
    # CG-08-24 MOVED 2026-12-01. detect_no_safe_square reads a stuck
    # piece off the board: it recalled 0.5% of 400 labelled
    # `trappedPiece` puzzles and named the played move on 0.0% of them.
    # The row now asks what the MOVE did, via
    # tactic_event_facts.trapped_after_move -- 41.2% recall, 0.0% on
    # mateIn2, 2.60% of 13,058 real decisions. Four candidate readings
    # were measured before that one was picked; the docstring there has
    # all four.
    "free_piece":           ("CG-08-25", "Loose piece", None),
    "back_rank_trap":       ("CG-08-35", "Back-rank weakness", None),
    "h7_attack":            ("CG-09-17", "Greek gift attack", None),
    "queen_knight_mate":    ("CG-09-19", "Queen and knight mate", None),
    "strong_knight_square": ("CG-11-07", "Outpost recognition", None),
    # REMOVED 2026-12-01. CG-12-11, CG-12-14 and CG-12-18 are now
    # served by services/pawn_structure_detectors.py. Measured on
    # 13,058 real decisions, the adapters here fired 0, 0 and 1,548
    # times: two never answered their row at all, and the third
    # answered a different question -- a static colour-complex read
    # with `executing_move: null`, where CG-12-18 asks whether a
    # PAWN MOVE gave up sustainable pawn control of a square.
}


# --------------------------------------------------------------------------
# aligned_tactic_puzzle_proof: a pin or skewer the MOVE created, proved
# off the board and attributed to the move by construction, since the
# move is an argument rather than something inferred afterwards.
# --------------------------------------------------------------------------

_ALIGNMENT_ROWS = {
    # kind       (CG row,      catalogue name)
    "skewer":    ("CG-08-09", "Skewer"),
}


def _alignment_adapter(kind: str):
    def run(ctx: MoveContext) -> Optional[Dict[str, Any]]:
        try:
            from services.aligned_tactic_puzzle_proof import (
                verify_created_alignment)
        except ImportError:                                    # noqa: BLE001
            return None
        proof = verify_created_alignment(ctx.board, ctx.move.uci(), kind)
        if not proof:
            return None
        out = {
            "kind": kind,
            "served_by": "services/aligned_tactic_puzzle_proof.py",
            "executing_move": ctx.move.uci(),
            "on_played_move": True,
            "recall_on_independent_labels": "64.8% of 400 Lichess "
                                            "`skewer` puzzles, against "
                                            "7.5% for detect_skewer",
        }
        if isinstance(proof, dict):
            out["proof"] = {k: v for k, v in proof.items()
                            if k not in ("board", "board_before")}
        return out
    return run


# --------------------------------------------------------------------------
# A detector that reconstructs the position BEFORE the move needs the
# move on the board's stack. ctx.after_board carries exactly one move,
# which is what detect_clearance_for_attack pops.
# --------------------------------------------------------------------------

def _clearance_adapter(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    try:
        from services.shape_detectors import detect_clearance_for_attack
    except ImportError:                                        # noqa: BLE001
        return None
    hits = [h for h in detect_clearance_for_attack(ctx.after_board)
            if str(h.get("pattern_id")) == "clearance_for_attack"]
    if not hits:
        return None
    chosen = hits[0]
    return {
        "pattern_id": "clearance_for_attack",
        "served_by": "services/shape_detectors.py, on the after-board",
        "executing_move": ctx.move.uci(),
        "on_played_move": True,
        "cleared_for": chosen.get("clearer_piece_type"),
        "targets": chosen.get("targets"),
        "evidence": chosen.get("evidence"),
        "count": len(hits),
    }


def _trapped_adapter(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    try:
        from services.tactic_event_facts import trapped_after_move
    except ImportError:                                        # noqa: BLE001
        return None
    import chess as _chess
    caught = trapped_after_move(ctx.board, ctx.move)
    if not caught:
        return None
    return {
        "mechanism": "trapped_piece",
        "served_by": "services/tactic_event_facts.py",
        "executing_move": ctx.move.uci(),
        "on_played_move": True,
        "trapped": [{"square": _chess.square_name(sq),
                     "loses_cp": -cost} for sq, cost in caught],
        "squares": [_chess.square_name(sq) for sq, _ in caught],
    }


# --------------------------------------------------------------------------
# deflection_puzzle_proof: 391 lines, carrying its own 2026-09-22
# measurement in its docstring, and called by nothing at all until today.
#
# THAT DOCSTRING'S 91.5% DOES NOT TRANSFER TO THIS ROW. It measured
# `build_deflection_proof`, the missed side, which carries a 100cp floor.
# Re-measured through this adapter on 400 of the same Lichess label on
# 2026-12-03: 85.5% counting a deflection anywhere in the played line,
# 59.8% requiring the played move itself to be the lure. A row does not
# inherit another function's recall, which is the whole reason for
# re-measuring rather than registering on the number already on file.
#
# The waiver registry said CG-08-14 Deflection was "board-provable;
# algorithm not yet written". The algorithm was written in September. This
# is precisely the failure this module's own docstring was written about:
# "the programme reported many of their rows as 'no algorithm at all'
# because the catalogue mapping never credited them." Mohit, 2026-12-03:
# "This is on you and you didn't do it."
#
# NO ENGINE NEEDED. The prover wants the line after the best move, and
# `pv_after_best` is already stored on the row. Measured 2026-12-03 over
# 150 analyses: of 687 moves losing 100cp or more, 595 carry one (86.6%).
# The prover applies its own 100cp floor, so that is the real denominator
# and not a sample of it.
# --------------------------------------------------------------------------

_DEFLECTION_FACTS = (
    "guard_piece", "guard_square", "guard_forced_to",
    "target_square", "target_piece", "lure_move",
    "deflection_ply_in_line", "deflection_is_immediate",
    "payoff_move", "payoff_ply_in_line",
)


def _deflection_adapter(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    try:
        from services.deflection_puzzle_proof import (
            build_deflection_proof, verify_created_deflection)
    except ImportError:                                        # noqa: BLE001
        return None
    row = ctx.row or {}
    played = ctx.move.uci()

    def _facts(d: Dict[str, Any]) -> Dict[str, Any]:
        return {k: d[k] for k in _DEFLECTION_FACTS if k in d}

    # He PLAYED one. The lure has to be the move itself. A deflection that
    # only appears four plies into the engine's continuation is something
    # the LINE does, not something he did, and crediting him for it is the
    # attribution error this programme keeps rediscovering -- so
    # `deflection_is_immediate` is required rather than reported.
    # A deflection that lands later in the line is NOT false -- measured
    # 2026-12-03 on 400 puzzles, requiring immediacy took recall on
    # Lichess's own `deflection` label from 85.5% to 59.8%, so about a
    # third of the
    # motif genuinely resolves two or more plies in. It is a DIFFERENT
    # claim: "the line you played contains a deflection", not "you
    # deflected". Two outcomes rather than one threshold, so a caption
    # can say the true sentence instead of the available one.
    hit = verify_created_deflection(ctx.board, played,
                                    row.get("pv_after_played") or ())
    if isinstance(hit, dict):
        immediate = bool(hit.get("deflection_is_immediate"))
        return {
            "outcome": "delivered" if immediate else "delivered_in_line",
            "mechanism": "deflection",
            "served_by": "services/deflection_puzzle_proof.py",
            "executing_move": played,
            "on_played_move": immediate,
            "deflection_ply_in_line": hit.get("deflection_ply_in_line"),
            "proof": _facts(hit),
            # Measured through THIS adapter, n=400, 2026-12-03. The
            # 91.5% in the prover's docstring is NOT this number: that
            # run measured `build_deflection_proof` on the missed side,
            # and quoting it here would be one function vouching for
            # another.
            "recall_on_independent_labels": (
                "on 400 Lichess `deflection` puzzles, 2026-12-03: 59.8% "
                "as an immediate deflection, 85.5% counting later plies; "
                "cross-fire 3.0%, all 12 on `discoveredAttack`"),
        }

    # He MISSED one: the best move was a deflection and he played something
    # else. The prover refuses cp_loss under 100 on its own.
    bundle = build_deflection_proof(
        ctx.board, played,
        row.get("best_move_uci") or row.get("best_move") or "",
        row.get("pv_after_best") or (),
        row.get("cp_loss"))
    if bundle is None:
        return None
    facts = bundle.verifier.facts[0] if bundle.verifier.facts else {}
    return {
        "outcome": "missed",
        "mechanism": "deflection",
        "served_by": "services/deflection_puzzle_proof.py",
        "executing_move": row.get("best_move_uci") or row.get("best_move"),
        "played_instead": played,
        "on_played_move": False,
        "proof": _facts(facts if isinstance(facts, dict) else {}),
        # The missed side has NO measurement of its own yet. The 2026-12-03
        # run measured only the delivered side, because a Lichess solution
        # is evidence of a deflection played and not of one passed over.
        # Saying so is the difference between an unmeasured row and a row
        # borrowing a number.
        "recall_on_independent_labels": None,
        "measurement_status": "the missed side is unmeasured; the "
                              "delivered side read 85.5% on 400 Lichess "
                              "`deflection` puzzles on 2026-12-03",
    }


register(DetectorSpec(
    detector_id="CG-08-24", name="Trapped piece",
    quality_id="motif:trapped_piece",
    fn=_trapped_adapter,
    needs=frozenset({"after_board"}),
))


register(DetectorSpec(
    detector_id="CG-08-14", name="Deflection",
    # The prover's own constant, so the grade follows the thing measured.
    # It has no entry in detector_quality yet, which fails closed to
    # SHADOW -- correct until the measurement below is on file.
    quality_id="tactic:deflection_with_stored_payoff",
    fn=_deflection_adapter,
    needs=frozenset(),
))


register(DetectorSpec(
    detector_id="CG-08-21", name="Clearance sacrifice",
    quality_id="shape:clearance_for_attack",
    fn=_clearance_adapter,
    needs=frozenset({"after_board"}),
))


for _kind, (_did, _name) in _ALIGNMENT_ROWS.items():
    register(DetectorSpec(
        detector_id=_did, name=_name,
        quality_id="alignment:%s" % _kind,
        fn=_alignment_adapter(_kind),
        needs=frozenset(),
    ))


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
            # SIGNATURE READ, NOT GUESSED. These take
            # (board, user_move: SAN, best_move: SAN, context) and parse
            # the move with board.parse_san. My first version called
            # fn(board, move) and swallowed the TypeError, so all four
            # adapters were dark -- found by the simulated review, where
            # they never fired across 1,381 decisions.
            san = ctx.row.get("move")
            if not san:
                try:
                    san = ctx.board.san(ctx.move)
                except Exception:                              # noqa: BLE001
                    return None
            best_san = ctx.row.get("best_move") or san
            res = fn(ctx.board, san, best_san, {})
        except TypeError as exc:
            # a signature mismatch is a mapping error, and silence here
            # is what hid these four for a whole build
            return {"adapter_error": "signature mismatch: %s" % exc,
                    "fn": fn_name}
        except Exception:                                      # noqa: BLE001
            return None
        # A DetectorResult object is ALWAYS truthy, so `if not res` let
        # every one of these fire on every move with detected=False. The
        # verdict is the `detected` flag, not the presence of a result.
        if res is None:
            return None
        detected = (res.get("detected") if isinstance(res, dict)
                    else getattr(res, "detected", None))
        if not detected:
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
    "concept_prophylactic_king_tuck":
                                 ("CG-17-10", "Prophylactic planning"),
    "concept_rook_open_file":    ("CG-11-08", "Open-file control"),
    "concept_rook_seventh":      ("CG-11-10", "Seventh-rank occupation"),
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


# --------------------------------------------------------------------------
# The conditioned-rate engine: 125 catalogue rows behind one algorithm.
#
# These are PLAYER-scope. "Does he err more after a loss than after a
# win" is not a question about a move, and answering it from one move is
# the exact mistake the catalogue's MUST NOT FIRE clauses forbid. The
# engine compares a slice against the SAME player's matched baseline and
# runs a significance test, and it reports the minimum detectable effect
# so a null can be told from an absence of power.
#
# Only the rows the engine can actually run are registered. The rest keep
# their waiver, which already names the prerequisite each is waiting on --
# registering a row that can never fire is the dark-detector problem this
# bus exists to prevent.
# --------------------------------------------------------------------------

def _conditioned_rate_adapter(row):
    def run(ctx) -> Optional[Dict[str, Any]]:
        pd = getattr(ctx, "player_data", None)
        if pd is None:
            return {"_skipped": "no player data loaded"}
        try:
            from services.behaviour_conditioned_rate import (
                Definition, evaluate)
            from data.conditioned_rate_definitions import to_definition
        except ImportError:
            return {"_skipped": "conditioned-rate engine unavailable"}
        try:
            d = to_definition(row)
        except Exception:                                      # noqa: BLE001
            # not every Row carries a complete configuration; that is a
            # blocked row, not a broken one
            return {"_skipped": "row has no runnable definition"}
        try:
            v = evaluate(d, pd)
        except Exception as exc:                               # noqa: BLE001
            return {"_skipped": "engine declined: %s" % exc}
        # Field names read off Verdict rather than guessed. The first
        # version asked for delta_pp and slice_n, which do not exist, so
        # every fire carried None where its numbers should have been and
        # looked like a verdict with no evidence behind it.
        verdict = {
            "fired": bool(getattr(v, "fired", False)),
            "delta": getattr(v, "delta", None),
            "p": getattr(v, "p_value", None),
            "mde_pp": getattr(v, "mde_pp", None),
            "underpowered": getattr(v, "underpowered", None),
            "slice": [getattr(v, "slice_num", None),
                      getattr(v, "slice_den", None)],
            "baseline": [getattr(v, "base_num", None),
                         getattr(v, "base_den", None)],
            "reason": getattr(v, "reason", None),
            "served_by": "services/behaviour_conditioned_rate.py",
        }
        if not verdict["fired"]:
            # A MEASURED NULL IS A RESULT, BUT ONLY WITH ITS POWER.
            # Returning None here threw away the one number that tells
            # "he does not do this" from "the sample could not have
            # shown it". The simulated review then reported that three
            # players built with specific faults triggered nothing, with
            # no way to see whether the detectors were wrong or the
            # sample was too small. The null travels now.
            verdict["_null"] = True
            return verdict
        if row.confound:
            verdict["confound"] = " ".join(row.confound.split())
        return verdict
    return run


def _register_conditioned_rate_rows() -> int:
    try:
        from data.conditioned_rate_definitions import ROWS
    except ImportError:
        return 0
    n = 0
    for row in ROWS:
        if row.status not in ("READY", "OBSERVATION", "EPISODE"):
            continue
        if not (row.slice_key and row.metric_key):
            continue
        try:
            register(DetectorSpec(
                detector_id=row.detector_id,
                name=row.name,
                quality_id="behaviour:%s" % row.detector_id.lower().replace(
                    "-", "_"),
                fn=_conditioned_rate_adapter(row),
                scope="player",
            ))
            n += 1
        except ValueError:
            continue          # already served by a move-scope detector
    return n


CONDITIONED_RATE_REGISTERED = _register_conditioned_rate_rows()
