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


# --------------------------------------------------------------------------
# Attention and board awareness: ten rows, one description of the move he
# should have played. No engine -- best_move_uci is stored on every row.
#
# Four of the fourteen are NOT here and stay waived, because they need
# something a single move cannot show: CG-05-01 tunnel vision and CG-05-14
# repeated oversight are patterns across positions, and CG-05-02 and
# CG-05-10 need the opponent's previous move.
# --------------------------------------------------------------------------

from services.missed_kind import (                              # noqa: E402
    describe_miss, own_piece_left_hanging)

_MISS_ROWS = {
    "CG-05-04": ("Opposite-wing blindness", "opposite_wing"),
    "CG-05-05": ("Long-range piece blindness", "is_long_range"),
    "CG-05-06": ("Knight-threat blindness", "is_knight_move"),
    "CG-05-07": ("Backward-move blindness", "is_backward"),
    "CG-05-08": ("Quiet-move blindness", "is_quiet"),
    "CG-05-09": ("Discovered-attack blindness", "is_discovered"),
    "CG-05-13": ("Board-edge neglect", "on_edge"),
}


def _miss_detector(axis: str):
    def run(ctx: MoveContext) -> Optional[Dict[str, Any]]:
        miss = describe_miss(ctx.board, ctx.move,
                             ctx.row.get("best_move_uci"), ctx.cp_loss)
        if miss is None or not getattr(miss, axis):
            return None
        return {
            "axis": axis,
            "best_move": miss.best_uci,
            "played": miss.played_uci,
            "cp_loss": miss.cp_loss,
            "claim": "the board fact for this move; whether he is blind to "
                     "this kind of move is a rate over many positions",
        }
    return run


for _did, (_name, _axis) in _MISS_ROWS.items():
    register(DetectorSpec(
        detector_id=_did, name=_name,
        quality_id="gap:missed_tactic:%s" % _axis,
        fn=_miss_detector(_axis),
    ))


def _own_piece_neglect(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    return own_piece_left_hanging(ctx.board, ctx.move)


register(DetectorSpec("CG-05-03", "Own-piece neglect",
                      "gap:piece_safety:left_loose", _own_piece_neglect))


def _attacking_distraction(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    """CG-05-11: his move makes a threat AND leaves something of his own
    free to take. Both halves required, which is what separates it from
    plain carelessness."""
    miss = describe_miss(ctx.board, ctx.move,
                         ctx.row.get("best_move_uci"), ctx.cp_loss)
    if miss is None or not miss.played_was_forcing:
        return None
    loose = own_piece_left_hanging(ctx.board, ctx.move)
    if not loose:
        return None
    return {"played": miss.played_uci, "best_move": miss.best_uci,
            "loose": loose["loose"], "cp_loss": miss.cp_loss}


def _defensive_distraction(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    """CG-05-12: he answered passively when the better move was active."""
    miss = describe_miss(ctx.board, ctx.move,
                         ctx.row.get("best_move_uci"), ctx.cp_loss)
    if miss is None:
        return None
    if miss.played_was_forcing or miss.is_quiet:
        return None                      # the best move was quiet too
    # Structured, not prose. The caption guard flagged the sentence that
    # used to live here: a player-facing line must come from the central
    # caption layer so it is auto-verified, and a detector emitting its
    # own wording routes round that.
    return {"played": miss.played_uci, "best_move": miss.best_uci,
            "cp_loss": miss.cp_loss,
            "best_was_forcing": True, "played_was_forcing": False}


register(DetectorSpec("CG-05-11", "Attacking distraction",
                      "gap:king_safety:attacking_distraction",
                      _attacking_distraction))
register(DetectorSpec("CG-05-12", "Defensive distraction",
                      "gap:piece_activity:passive_defence",
                      _defensive_distraction))


# --------------------------------------------------------------------------
# Attack, defence and fundamentals: thin readings of services/board_facts.
# No engine; cp_loss and best_move_uci are already stored on every row.
# --------------------------------------------------------------------------

from services import board_facts as _bf                        # noqa: E402


def _attacking_superiority(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    att, dfn = _bf.zone_pressure(ctx.board, ctx.board.turn)
    if att < 2 or att <= dfn:
        return None
    return {"attackers": att, "defenders": dfn, "move": ctx.move.uci()}


def _opening_attacking_lines(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    if not _bf.opens_line_to_king(ctx.board, ctx.move):
        return None
    att, dfn = _bf.zone_pressure(ctx.board, ctx.board.turn)
    return {"move": ctx.move.uci(), "attackers_before": att,
            "defenders": dfn}


def _sacrifice_soundness(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    """He gave material. Whether that was sound is the stored cp_loss,
    which is the one thing here that is not a board fact -- and is said
    so rather than dressed up as judgement."""
    if not _bf.square_is_losing(ctx.board, ctx.move):
        return None
    return {"move": ctx.move.uci(), "cp_loss": ctx.cp_loss,
            "sound": ctx.cp_loss < 50.0,
            "basis": "stored engine cp_loss, not a board fact"}


def _standing_threat(board: Any) -> Optional[Any]:
    """A plainly winning capture the opponent has if he is given the move.

    `winning_capture` on a null-moved board, the same primitive
    `_threat_recognition` uses, so "a concrete threat" means one thing in
    this file.
    """
    probe = board.copy(stack=False)
    try:
        probe.push(chess.Move.null())
    except Exception:                                          # noqa: BLE001
        return None
    return _bf.winning_capture(probe)


def _king_evacuation(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    """Did he walk the king out of concrete danger, or miss the chance to?

    The canonical row says "moves king toward a demonstrably safer refuge
    TO RESOLVE A CONCRETE THREAT, or misses a viable evacuation", and
    excludes a "routine king move" and a "forced check response with no
    choice".

    The first version of this asked only whether a king move reduced the
    attacker count on the king zone. Measured on 13,058 real decisions it
    fired 738 times, and on 274 of those -- 37% -- no threat stood against
    him at all. Those are the catalogue's routine king moves.
    """
    board = ctx.board
    mover = board.turn
    in_check = board.is_check()
    threat = None if in_check else _standing_threat(board)
    if threat is None and not in_check:
        return None                      # a routine king move, by the row

    # "forced check response with no choice": one legal move is not a
    # decision, so there is nothing to credit or to coach.
    choices = board.legal_moves.count()
    if choices <= 1:
        return None

    before_att, _ = _bf.zone_pressure(board, not mover)

    def _relief(move: Any) -> Optional[int]:
        """Attackers removed from the king zone by this king move, or None
        if it is not a king move or does not help."""
        pc = board.piece_at(move.from_square)
        if pc is None or pc.piece_type != chess.KING:
            return None
        nxt = board.copy(stack=False)
        nxt.push(move)
        att, _ = _bf.zone_pressure(nxt, mover)
        return (before_att - att) if att < before_att else None

    def _answered(nxt: Any) -> bool:
        """Is the threat that STOOD no longer a winning capture?

        Not "does the opponent have any winning capture", which two
        earlier versions of this asked and which is a different question.
        On `8/4r3/7p/2p3k1/P1B3P1/1P2R1P1/4K1P1/8 b` the threat was Rxe7;
        Black answered it with Rxe3+, taking the rook that made it. The
        opponent then has Kxe3 -- a recapture in an even trade -- and
        reading that as an unanswered threat reported a MISSED evacuation
        for a move that dealt with the threat directly.

        A loss his move newly created is piece safety's finding, not this
        row's.
        """
        if in_check:
            return True                  # he is out of check or it is illegal
        if threat is None:
            return True
        if threat not in nxt.legal_moves:
            return True
        return _bf.capture_gain(nxt, threat) <= 0

    played_relief = _relief(ctx.move)
    after = ctx.after_board
    resolved = _answered(after)

    if played_relief is not None:
        return {"side": "taken", "move": ctx.move.uci(),
                "in_check": in_check,
                "threat_before": threat.uci() if threat is not None else None,
                "attackers_before": before_att,
                "attackers_after": before_att - played_relief,
                "threat_resolved": resolved,
                "legal_moves": choices}

    # THE MISSED SIDE, which the row asks for in the same sentence and
    # which was never implemented: an evacuation was available and he
    # played something else that left the danger standing.
    if resolved:
        return None                      # he answered it another way
    best = None
    for mv in board.legal_moves:
        rel = _relief(mv)
        if rel is None:
            continue
        nxt = board.copy(stack=False)
        nxt.push(mv)
        if not _answered(nxt) or _bf.winning_capture(nxt) is not None:
            continue                     # not a refuge, just a different seat
        if best is None or rel > best[1]:
            best = (mv, rel)
    if best is None:
        return None                      # no viable evacuation existed
    # Whether anything OTHER than a king move also answered the threat.
    # On `r1b1k1nr/pppp1ppp/2n5/2b1p1q1/2B1P3/8/PPPP1PPP/RNBQK2R w` the
    # evacuation Kf1 does answer Qxg2 -- and Nf3 answers it better. The
    # board can say an evacuation existed; it cannot say the king walk was
    # the move. So the count travels with the finding and whoever writes
    # to a surface decides what to require of it, rather than this row
    # quietly asserting he should have walked.
    others = 0
    for mv in board.legal_moves:
        pc = board.piece_at(mv.from_square)
        if pc is not None and pc.piece_type == chess.KING:
            continue
        nxt = board.copy(stack=False)
        nxt.push(mv)
        if _answered(nxt) and _bf.winning_capture(nxt) is None:
            others += 1
    return {"side": "missed", "move": ctx.move.uci(),
            "in_check": in_check,
            "threat_before": threat.uci() if threat is not None else None,
            "evacuation_available": best[0].uci(),
            "attackers_before": before_att,
            "attackers_after_evacuating": before_att - best[1],
            "other_answers_existed": others,
            "legal_moves": choices}


def _threat_recognition(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    """A real material threat stood against him. Did his move answer it?
    'Real' means a plainly winning capture exists for the opponent, not
    that the engine dislikes the position.

    `still_there` is about THAT capture: it is still legal after his move
    and still wins. It used to be "any winning capture exists after his
    move", so a bishop that ran from one attacker to a square where another
    piece takes it read as the first threat still standing, with a threat
    move that was no longer legal (76 costly moves on the cohort copy,
    27 Dec). A different capture he allowed is a different event, named
    `new_capture` and kept out of `answered`. CG-20-01/02 (a man newly left
    hanging) and CG-20-08 (a one-capture refutation, at 200 cp or more)
    cover most of those moves, but not all: 65 of the 76."""
    after = ctx.after_board
    before = ctx.board.copy(stack=False)
    try:
        before.push(chess.Move.null())
    except Exception:                                          # noqa: BLE001
        return None
    standing = _bf.winning_capture(before)
    if standing is None:
        return None
    still = (standing in after.legal_moves
             and _bf.capture_gain(after, standing) > 0)
    other, other_gain = None, 0
    for mv in after.legal_moves:
        if mv == standing:
            continue
        gain = _bf.capture_gain(after, mv)
        if gain > other_gain:
            other, other_gain = mv, gain
    # A reader must read `answered` AND `new_capture`: answered=True can sit
    # on a costly move that lost something else (new_capture names it).
    return {"threat_before": standing.uci(),
            "still_there": still,
            "answered": not still,
            "new_capture": other.uci() if other is not None else None,
            "move": ctx.move.uci()}


def _basic_piece_safety(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    mover = ctx.board.turn
    before = set(_bf.hanging_men(ctx.board, mover))
    after = set(_bf.hanging_men(ctx.after_board, mover))
    saved = before - after
    left = before & after
    if not before:
        return None
    return {"was_hanging": [chess.square_name(s) for s in sorted(before)],
            "saved": [chess.square_name(s) for s in sorted(saved)],
            "still_hanging": [chess.square_name(s) for s in sorted(left)],
            "move": ctx.move.uci()}


def _piece_value_understanding(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    if not _bf.square_is_losing(ctx.board, ctx.move):
        return None
    return {"move": ctx.move.uci(),
            "note": "the man moved can be taken for less than it is worth"}


def _capture_awareness(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    win = _bf.winning_capture(ctx.board)
    if win is None:
        return None
    return {"capture_available": win.uci(), "took_it": win == ctx.move,
            "move": ctx.move.uci()}


def _attacker_defender_counting(ctx: MoveContext) -> Optional[Dict]:
    if not _bf.square_is_losing(ctx.board, ctx.move):
        return None
    sq = ctx.move.to_square
    after = ctx.after_board
    return {"square": chess.square_name(sq),
            "attackers": len(after.attackers(not ctx.board.turn, sq)),
            "defenders": len(after.attackers(ctx.board.turn, sq)),
            "move": ctx.move.uci()}


def _centre_control(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    mover = ctx.board.turn
    before = _bf.centre_control(ctx.board, mover)
    after = _bf.centre_control(ctx.after_board, mover)
    if after <= before:
        return None
    return {"centre_before": before, "centre_after": after,
            "move": ctx.move.uci()}


def _special_rules(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    kind = _bf.is_special_move(ctx.board, ctx.move)
    if kind is None:
        return None
    return {"rule": kind, "move": ctx.move.uci()}


def _stalemate_understanding(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    after = ctx.after_board
    if not after.is_stalemate():
        return None
    ev = ctx.eval_before
    return {"move": ctx.move.uci(), "eval_before": ev,
            "threw_a_win": bool(ev is not None and ev > 200),
            "saved_a_loss": bool(ev is not None and ev < -200)}


_FACT_ROWS = [
    ("CG-13-05", "Attacking superiority", "gap:king_safety:zone_pressure",
     _attacking_superiority, frozenset()),
    ("CG-13-06", "Opening attacking lines", "gap:king_safety:line_opened",
     _opening_attacking_lines, frozenset()),
    ("CG-13-07", "Sacrifice soundness", "gap:piece_safety:sacrifice_sound",
     _sacrifice_soundness, frozenset()),
    ("CG-13-16", "Threat recognition", "gap:missed_tactic:threat_answered",
     _threat_recognition, frozenset({"after_board"})),
    ("CG-13-19", "King evacuation", "gap:king_safety:evacuation",
     _king_evacuation, frozenset({"after_board"})),
    ("CG-07-02", "Basic piece safety", "gap:piece_safety:basic",
     _basic_piece_safety, frozenset({"after_board"})),
    ("CG-07-03", "Piece value understanding", "gap:piece_safety:value",
     _piece_value_understanding, frozenset()),
    ("CG-07-06", "Stalemate understanding", "gap:endgame_technique:stalemate",
     _stalemate_understanding, frozenset({"after_board"})),
    ("CG-07-07", "Capture awareness", "gap:missed_tactic:capture_seen",
     _capture_awareness, frozenset()),
    ("CG-07-08", "Attacker-defender counting", "gap:piece_safety:counting",
     _attacker_defender_counting, frozenset({"after_board"})),
    ("CG-07-12", "Center-control understanding",
     "gap:opening_knowledge:centre", _centre_control,
     frozenset({"after_board"})),
    ("CG-07-14", "Special-rule understanding",
     "gap:opening_knowledge:special_rule", _special_rules, frozenset()),
]

for _did, _name, _qid, _fn, _needs in _FACT_ROWS:
    register(DetectorSpec(detector_id=_did, name=_name, quality_id=_qid,
                          fn=_fn, needs=_needs))


# --------------------------------------------------------------------------
# Mistake signatures: what KIND of error it was. All from the stored row
# plus the board -- no engine. The cp_loss floor is the catalogue's.
# --------------------------------------------------------------------------

BLUNDER_CP = 200.0
MISTAKE_CP = 100.0


def _hanging_after(ctx: MoveContext, piece_types) -> Optional[Dict[str, Any]]:
    mover = ctx.board.turn
    before = set(_bf.hanging_men(ctx.board, mover))
    after_board = ctx.after_board
    out = []
    for sq in _bf.hanging_men(after_board, mover):
        p = after_board.piece_at(sq)
        if p is None or p.piece_type not in piece_types:
            continue
        if sq in before and sq != ctx.move.to_square:
            continue                      # it was already hanging
        out.append(chess.square_name(sq))
    if not out:
        return None
    return {"left_hanging": out, "move": ctx.move.uci(),
            "cp_loss": ctx.cp_loss}


def _hanging_piece(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    return _hanging_after(ctx, (chess.KNIGHT, chess.BISHOP, chess.ROOK,
                                chess.QUEEN))


def _hanging_pawn(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    return _hanging_after(ctx, (chess.PAWN,))


def _missed_free_material(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    win = _bf.winning_capture(ctx.board)
    if win is None or win == ctx.move or ctx.cp_loss < MISTAKE_CP:
        return None
    return {"available": win.uci(), "played": ctx.move.uci(),
            "cp_loss": ctx.cp_loss}


def _unfavorable_exchange(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    if not ctx.board.is_capture(ctx.move):
        return None
    if not _bf.square_is_losing(ctx.board, ctx.move):
        return None
    return {"move": ctx.move.uci(), "cp_loss": ctx.cp_loss}


def _king_exposure_mistake(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    mover = ctx.board.turn
    before_att, _ = _bf.zone_pressure(ctx.board, not mover)
    after_att, _ = _bf.zone_pressure(ctx.after_board, not mover)
    if after_att <= before_att or ctx.cp_loss < MISTAKE_CP:
        return None
    return {"attackers_before": before_att, "attackers_after": after_att,
            "cp_loss": ctx.cp_loss, "move": ctx.move.uci()}


def _one_move_blunder(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    """A big error the opponent refutes with a single capture. The
    distinction from CG-20-09 is whether the refutation is one move."""
    if ctx.cp_loss < BLUNDER_CP:
        return None
    punish = _bf.winning_capture(ctx.after_board)
    if punish is None:
        return None
    return {"refutation": punish.uci(), "cp_loss": ctx.cp_loss,
            "move": ctx.move.uci()}


def _multi_move_blunder(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    if ctx.cp_loss < BLUNDER_CP:
        return None
    if _bf.winning_capture(ctx.after_board) is not None:
        return None                       # one move punishes it
    return {"cp_loss": ctx.cp_loss, "move": ctx.move.uci(),
            "no_single_capture_refutes": True}


def _positional_blunder(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    """A serious error with no tactic as the mechanism: nothing hangs, no
    capture refutes it, and the move itself was quiet."""
    if ctx.cp_loss < BLUNDER_CP:
        return None
    if _bf.winning_capture(ctx.after_board) is not None:
        return None
    if _hanging_piece(ctx) or _hanging_pawn(ctx):
        return None
    if ctx.board.is_capture(ctx.move) or ctx.board.gives_check(ctx.move):
        return None
    return {"cp_loss": ctx.cp_loss, "move": ctx.move.uci(),
            "mechanism": "no_tactical_refutation_found"}


def _unforced_error(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    """A serious error where a sound alternative was plainly available.
    Engine-tier: 'plainly available' means several moves were within
    40cp, which is exactly the sound-alternatives set."""
    if ctx.cp_loss < MISTAKE_CP or not ctx.multipv:
        return None
    best = ctx.multipv[0][0]
    sound = [m for sc, m in ctx.multipv if (best - sc) <= 40.0]
    if len(sound) < 3:
        return None
    return {"sound_alternatives": len(sound), "cp_loss": ctx.cp_loss,
            "move": ctx.move.uci()}


_SIGNATURE_ROWS = [
    ("CG-20-01", "Hanging piece", "gap:piece_safety:hanging_piece",
     _hanging_piece, frozenset({"after_board"})),
    ("CG-20-02", "Hanging pawn", "gap:piece_safety:hanging_pawn",
     _hanging_pawn, frozenset({"after_board"})),
    ("CG-20-03", "Missed free material", "gap:missed_tactic:free_material_seen",
     _missed_free_material, frozenset()),
    ("CG-20-04", "Unfavorable exchange", "gap:piece_safety:bad_exchange",
     _unfavorable_exchange, frozenset()),
    ("CG-20-07", "King exposure mistake", "gap:king_safety:self_exposure",
     _king_exposure_mistake, frozenset({"after_board"})),
    ("CG-20-08", "One-move blunder", "gap:piece_safety:one_move_blunder",
     _one_move_blunder, frozenset({"after_board"})),
    ("CG-20-09", "Multi-move blunder", "gap:calculation_depth:multi_move",
     _multi_move_blunder, frozenset({"after_board"})),
    ("CG-20-10", "Positional blunder", "gap:pawn_structure:positional_blunder",
     _positional_blunder, frozenset({"after_board"})),
    ("CG-20-18", "Unforced error", "gap:piece_safety:unforced",
     _unforced_error, frozenset({"multipv"})),
]

for _did, _name, _qid, _fn, _needs in _SIGNATURE_ROWS:
    register(DetectorSpec(detector_id=_did, name=_name, quality_id=_qid,
                          fn=_fn, needs=_needs))


# --------------------------------------------------------------------------
# Five session and outcome rows that were waived for a reason that was
# not true. Checking prod to answer Mohit honestly showed the data had
# been there all along: played_at_utc on 100% of 26,476 games and
# termination on 99.0%, carrying timeout 3,512 and abandonment 1,982.
# --------------------------------------------------------------------------
from services import detector_session_outcomes  # noqa: E402,F401


# --------------------------------------------------------------------------
# The nineteen remaining Pawn-structure rows. Built after CG-12-01 and
# CG-12-05 were measured firing on 36.7% and 19.1% of every decision for
# the same reason -- each asked what the board CONTAINED, not what the
# move DID -- and after reading all 21 "must not fire" columns together
# showed they exclude the same three things: forced, nominal, justified.
# That gate lives once, in services/pawn_structure_facts.py.
# --------------------------------------------------------------------------
from services import pawn_structure_detectors  # noqa: E402,F401


# --------------------------------------------------------------------------
# Tactical-motif rows the board can prove on its own. The fifteen already
# served here are served by shape_detectors, whose every function reads
# `detect_x(board)` -- a census of the position, which is the one thing
# these rows' own "must not fire" columns refuse. The mechanism and the
# payoff live once, in services/tactic_event_facts.py, and the payoff is
# proved exhaustively off the board because a stored PV is present on
# only 30.9% of moves.
# --------------------------------------------------------------------------
from services import tactic_motif_detectors  # noqa: E402,F401


# --------------------------------------------------------------------------
# The eleven EPISODE rows. All eleven are defined in
# data/conditioned_rate_definitions.py with no slice_key and no
# metric_key, so the conditioned-rate registration loop skipped every
# one of them and no runner has ever executed them. An episode question
# is not a slice-against-baseline rate, and registering them at
# scope="game" would have been worse than waiving them: the bus has no
# game-scope runner, so they would have counted as registered and been
# unable to answer.
# --------------------------------------------------------------------------
from services import detector_episode_rows  # noqa: E402,F401


# --------------------------------------------------------------------------
# The first two Active Diagnostic rows, CG-05-02 and CG-05-10. Both are
# GAME-mode: they read decisions already played and need nothing from
# the player, which is why they come before any assessment row. Neither
# writes a new threat reader -- they invert the already-measured witness
# in defensive_move_puzzle_proof, so the recall ceiling they inherit is
# a recorded number rather than a hope.
# --------------------------------------------------------------------------
from services import detector_attention_rows  # noqa: E402,F401

# --------------------------------------------------------------------------
# The cognitive slice: CG-15-06, CG-15-08 and CG-24-02, which run on
# probe answers rather than on a played game. They are player scope and
# declare the "probes" need, so they are SKIPPED with a reason wherever
# no probe evidence exists -- which is everywhere today. That is the
# intended state: the rows are built and visible as unanswered, instead
# of absent and mistakeable for rows nobody needs.
# --------------------------------------------------------------------------
from services import detector_cognitive_rows  # noqa: E402,F401


# --------------------------------------------------------------------------
# Composite profiles: the 25 CG-25 rows, built on Mohit's ruling of
# 2026-11-30 ("build them fully, assume inputs are correct").
#
# Imported last, after every detector they read has registered, so a
# composite naming an id that does not exist fails at import rather than
# going quiet in production. They run on their own scope and their own
# runner, because combining verdicts needs the other detectors' output
# and no move or player context can supply it.
# --------------------------------------------------------------------------
from services import detector_composites  # noqa: E402,F401


# --------------------------------------------------------------------------
# Apply the measurements on file to the gate.
#
# Until 2026-12-04 `detector_evidence.install()` was called by
# scripts/build_detector_board.py and by tests, and NOWHERE in the running
# application -- server.py does not import services.detector_evidence at
# all. So the 43 measurements granted grades inside the board builder and
# inside no live process, and the board printed "12 CAPTION -- allowed to
# speak to a player" for detectors that were shadow in production.
#
# It belongs here rather than in server.py for two reasons: this is the
# module that registers the detectors, so nothing can use the bus without
# having applied the evidence for it; and server.py is not the only entry
# point -- the analysis workers and the derivers import the catalogue
# without importing the app.
#
# Blast radius, measured before wiring it rather than assumed: install()
# flips exactly SEVEN quality_ids from is_authorized(CAPTION) False to
# True, all of them mate shapes --
#   shape:mate_in_one, shape:mate_in_two, shape:back_rank_mate,
#   shape:hook_mate, shape:arabian_mate, shape:smothered_mate,
#   shape:swallows_tail_mate
# -- and changes no other id's answer on any surface. A grade is still not
# a sentence: see services/detector_bus_moments.py for the read.
# --------------------------------------------------------------------------
from services import detector_evidence as _detector_evidence  # noqa: E402

_detector_evidence.install()
