"""Tactical-motif rows whose mechanism the board can prove on its own.

Fifteen of the forty-four Tactical-motif rows were already served, all of
them by `shape_detectors`, whose every function has the signature
`detect_x(board) -> List[Dict]`. That is a census of the position, and
these rows refuse a census in their own words: "mere adjacency to two
defended targets", "any collinear pieces", "two aligned pieces that do
not cooperate on the target", "blocking an irrelevant line", "check
solely by the moving piece".

So each row here is two steps and no more:

  1. MECHANISM   the geometry THIS MOVE created, read before and after
  2. PAYOFF      what that geometry forces, proved exhaustively off the
                 board by `services/tactic_payoff.py` -- ply 1 the move,
                 ply 2 every legal answer, ply 3 the best follow-up
                 capture on the motif's own squares

Both live in `services/tactic_event_facts.py`, which is also where the
abstention lives: a mechanism whose payoff is a sacrifice past the
three-ply horizon returns `abstain` and the row says nothing rather than
guess.

None of these calls an engine, a stored line, or a cp_loss. The board is
the whole evidence, which is what lets them run in the nightly deriver.

Measured on 13,058 real decisions from 400 real games (2026-12-01); the
rates are recorded against each row in
tests/test_tactic_motif_detectors.py.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

import chess

from services import tactic_event_facts as tef
from services.caption_facts import PIECE_VALUE_CP
from services.detector_bus import DetectorSpec, MoveContext, register
from services.tactic_payoff import MIN_TACTIC_GAIN_CP, forced_material_gain


def _names(squares) -> List[str]:
    return sorted(chess.square_name(s) for s in squares)


def _moved(ctx: MoveContext) -> Optional[chess.Piece]:
    return ctx.board.piece_at(ctx.move.from_square)


# ---------------------------------------------------------------------------
# CG-08-06  King fork
#   NOT: king moving into check, mere adjacency to two defended targets,
#        or an exchange with no forced benefit
# ---------------------------------------------------------------------------

def _king_fork(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    piece = _moved(ctx)
    if piece is None or piece.piece_type != chess.KING:
        return None
    # "King moving into check" needs no test: an illegal move never
    # reaches a detector. What needs a test is the other two refusals,
    # and both are the same test -- a square the king touches is not a
    # target unless taking it wins material.
    targets = tef.actionable_targets(ctx.after_board, ctx.move.to_square,
                                     ctx.board.turn)
    if len(targets) < 2:
        return None
    return tef.judge(ctx.board, ctx.move,
                     tef.Event("king_fork", targets,
                               {"targets": _names(targets)}))


# ---------------------------------------------------------------------------
# CG-08-11  Discovered check
#   NOT: check solely by the moving piece, blocked line, or incidental
#        discovery credited for an unrelated payoff
# ---------------------------------------------------------------------------

def _discovered_check(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    revealed = tef.revealed_checkers(ctx.board, ctx.move)
    if not revealed:
        return None
    # "Incidental discovery credited for an unrelated payoff" is why the
    # payoff is ATTRIBUTED, and the squares it is attributed to are the
    # ones the move brought under fire -- NOT the revealed slider's own
    # square, which is where my piece already stands and where no
    # follow-up capture of mine could ever land.
    exposed = tef.newly_attacked(ctx.board, ctx.move)
    if not exposed:
        return None
    return tef.judge(ctx.board, ctx.move,
                     tef.Event("discovered_check", exposed,
                               {"checking_from": _names(revealed),
                                "newly_under_fire": _names(exposed)}))


# ---------------------------------------------------------------------------
# CG-08-12  Double check
#   NOT: two attackers of a non-king target, checks on successive turns,
#        or an illegal position
# ---------------------------------------------------------------------------

def _double_check(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    after = ctx.after_board
    checkers = tef.checking_squares(after)
    if len(checkers) < 2:
        return None
    revealed = tef.revealed_checkers(ctx.board, ctx.move)
    if not revealed:
        return None               # both checks must not be the mover's
    # A DOUBLE CHECK NEEDS NO MATERIAL PAYOFF TO BE ONE.
    #
    # Every other row here is gated on forced material, because its
    # mechanism is worthless without one. This mechanism is not: the king
    # must move, which is the whole point of it, and the gain often
    # arrives several plies later. So the fire condition is the geometry
    # and the payoff is reported where it exists rather than required.
    gain = forced_material_gain(ctx.board, ctx.move)
    return {
        "mechanism": "double_check",
        "checking_from": _names(checkers),
        "revealed_from": _names(revealed),
        "mover_also_checks": ctx.move.to_square in checkers,
        "king_must_move": True,
        "forced_gain_cp": None if gain is None else int(gain),
        "squares": _names(checkers),
        "executing_move": ctx.move.uci(),
        "prover": tef.TACTIC_EVENT_VERSION,
    }


# ---------------------------------------------------------------------------
# CG-08-19  Interference
#   NOT: blocking an irrelevant line, ordinary blocking of check, or
#        removal of defender without an interposition
# ---------------------------------------------------------------------------

def _interference(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    if ctx.board.is_check():
        return None               # "ordinary blocking of check", by name
    severed = tef.interposed_between(ctx.board, ctx.move)
    if not severed:
        return None
    guarded = tuple(g for _, g, _ in severed)
    # AN INTERFERENCE IS A PRESSURE MOTIF, AND THE MEASUREMENT SAID SO.
    #
    # Gated on forced material this row produced 0 fires and 74
    # abstentions on 13,058 real decisions: every interposition offers a
    # piece, so the exhaustive prover sees a sacrifice, and the best
    # reply is always to guard the charge another way rather than take.
    # The row would have been silent for good.
    #
    # Its own words are "enabling a concrete gain", and an
    # interference's gain is that the charge became winnable. That is a
    # before-and-after question, decided by the same prover.
    won = tef.became_winnable(ctx.board, ctx.move, guarded)
    detail = {"severed": [{"guard": chess.square_name(a),
                           "was_guarding": chess.square_name(b),
                           "interposed_on": chess.square_name(c)}
                          for a, b, c in severed]}
    if won:
        return {
            "mechanism": "interference",
            "became_winnable": _names(won),
            "squares": _names(guarded),
            "executing_move": ctx.move.uci(),
            "prover": tef.TACTIC_EVENT_VERSION,
            **detail,
        }
    return tef.judge(ctx.board, ctx.move,
                     tef.Event("interference", guarded, detail))


# ---------------------------------------------------------------------------
# CG-08-30  Battery attack
#   NOT: two aligned pieces that do not cooperate on the target, or
#        generic doubled rooks without an actionable consequence
# ---------------------------------------------------------------------------

def _battery_attack(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    me = ctx.board.turn
    after = ctx.after_board
    pairs = tef.aligned_battery(after, ctx.move.to_square, me)
    if not pairs:
        return None
    targets = tuple(t for _, t in pairs)
    # A BATTERY'S CONSEQUENCE IS COUNTED, NOT SEARCHED.
    #
    # Measured: gating this row on forced material left it silent on a
    # textbook battery (two rooks on the d-file against a knight on d7),
    # because the knight simply steps aside and three plies score zero.
    # That is the pin's problem, dropped from the payoff prover on
    # 11-28 at 28.5% for a deferred payoff. The row's own words are
    # "their combined force enables a concrete attack", so the test is
    # the combined force: the target is under more fire than guard, and
    # it was not before this move.
    outgunned = tuple(t for t in targets if tef.outgunned(after, t, me)
                      and not tef.outgunned(ctx.board, t, me))
    detail = {"pairs": [{"rear": chess.square_name(r),
                         "target": chess.square_name(t)} for r, t in pairs]}
    if outgunned:
        return {
            "mechanism": "battery",
            "outgunned_targets": _names(outgunned),
            "pressure": {chess.square_name(t): [
                tef.pressure_on(after, t, me),
                tef.pressure_on(after, t, not me)] for t in outgunned},
            "squares": _names(targets),
            "executing_move": ctx.move.uci(),
            "prover": tef.TACTIC_EVENT_VERSION,
            **detail,
        }
    return tef.judge(ctx.board, ctx.move,
                     tef.Event("battery", targets, detail))


# ---------------------------------------------------------------------------
# CG-08-33  Cross-pin
#   NOT: two separate pinned pieces, parallel pins, or one decorative
#        line with no real constraint
# ---------------------------------------------------------------------------

def _rays_differ(lines: Tuple[Tuple[int, int], ...], square: int) -> bool:
    """Do these constraints run along genuinely different lines?

    "Parallel pins" is a named refusal, and two constraints on the same
    ray are one constraint counted twice. The direction from the pinned
    square to each slider is the test.
    """
    directions = set()
    for slider, _ in lines:
        df = chess.square_file(slider) - chess.square_file(square)
        dr = chess.square_rank(slider) - chess.square_rank(square)
        step = ((df > 0) - (df < 0), (dr > 0) - (dr < 0))
        directions.add(step)
        directions.add((-step[0], -step[1]))
    # Each line contributes a direction and its opposite, so one line is
    # two entries and two genuinely different lines are four.
    return len(directions) >= 4


def _cross_pin(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    me = ctx.board.turn
    after = ctx.after_board
    for square in sorted(chess.SquareSet(after.occupied_co[not me])):
        lines = tef.constrained_on_lines(after, square, me)
        if len(lines) < 2 or not _rays_differ(lines, square):
            continue
        # "One decorative line with no real constraint": the constraint
        # is real only if the piece cannot step off BOTH lines, which is
        # what the payoff proof measures -- it enumerates every reply.
        before = tef.constrained_on_lines(ctx.board, square, me)
        if len(before) >= 2 and _rays_differ(before, square):
            return None           # the cross-pin was already there
        rears = tuple(r for _, r in lines)
        return tef.judge(ctx.board, ctx.move,
                         tef.Event("cross_pin", rears + (square,),
                                   {"pinned": chess.square_name(square),
                                    "lines": [
                                        {"slider": chess.square_name(s),
                                         "behind": chess.square_name(r)}
                                        for s, r in lines]}))
    return None


# ---------------------------------------------------------------------------
# CG-08-22  Desperado
#   NOT: a healthy piece making an ordinary capture, sound voluntary
#        sacrifice unrelated to imminent loss, or capture that worsens
#        the outcome
# ---------------------------------------------------------------------------

def _desperado(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    if not tef.doomed_before_move(ctx.board, ctx.move.from_square):
        return None               # "a healthy piece", by name
    captured = ctx.board.piece_at(ctx.move.to_square)
    if captured is None:
        return None               # it has to take something with it
    # "Capture that worsens the outcome": the comparison is against the
    # best this doomed piece could otherwise do, not against zero. And
    # "extracts EXTRA material" needs a second comparison, against
    # walking away -- 33 of the first draft's fires were a doomed bishop
    # taking a pawn for exactly the floor its best alternative reached,
    # which extracts nothing extra.
    mine = None
    quiet = None
    for mv in ctx.board.legal_moves:
        if mv.from_square != ctx.move.from_square or mv == ctx.move:
            continue
        gain = forced_material_gain(ctx.board, mv)
        if gain is None:
            continue
        if mine is None or gain > mine:
            mine = gain
        if ctx.board.piece_at(mv.to_square) is None:
            if quiet is None or gain > quiet:
                quiet = gain
    played = forced_material_gain(ctx.board, ctx.move)
    if played is None:
        return None
    if mine is not None and played < mine:
        return None               # another square was better: not this row
    if quiet is not None and played <= quiet:
        return None               # it took something and gained nothing
    return {
        "mechanism": "desperado",
        "doomed_piece": chess.piece_name(
            ctx.board.piece_at(ctx.move.from_square).piece_type),
        "took": chess.piece_name(captured.piece_type),
        "extracted_cp": int(PIECE_VALUE_CP.get(captured.piece_type, 0)),
        "forced_gain_cp": int(played),
        "best_alternative_cp": None if mine is None else int(mine),
        "best_quiet_cp": None if quiet is None else int(quiet),
        "squares": [chess.square_name(ctx.move.to_square)],
        "executing_move": ctx.move.uci(),
        "prover": tef.TACTIC_EVENT_VERSION,
    }


# ---------------------------------------------------------------------------
# CG-08-26  Underpromotion
#   NOT: cosmetic underpromotion when queen equally wins, forced UI
#        choice, or promotion to queen
# ---------------------------------------------------------------------------

def _underpromotion(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    promotion = ctx.move.promotion
    if not promotion or promotion == chess.QUEEN:
        return None               # "promotion to queen", by name
    priced = tef.promotion_choices(ctx.board, ctx.move.from_square,
                                   ctx.move.to_square)
    mine = priced.get(promotion)
    queen = priced.get(chess.QUEEN)
    if mine is None:
        return None
    reason = None
    if queen is None:
        reason = "the queen promotion is not available here"
    elif mine > queen:
        reason = "more material by force than the queen"
    else:
        # "Cosmetic underpromotion when queen equally wins": the one
        # thing material cannot see is a stalemate, so it is asked
        # directly rather than inferred from the numbers.
        queened = ctx.board.copy(stack=False)
        queened.push(chess.Move(ctx.move.from_square, ctx.move.to_square,
                                promotion=chess.QUEEN))
        if queened.is_stalemate():
            reason = "the queen promotion is stalemate"
    if reason is None:
        return None
    return {
        "mechanism": "underpromotion",
        "promoted_to": chess.piece_name(promotion),
        "reason": reason,
        "forced_gain_cp": int(mine),
        "queen_would_force_cp": None if queen is None else int(queen),
        "squares": [chess.square_name(ctx.move.to_square)],
        "executing_move": ctx.move.uci(),
        "prover": tef.TACTIC_EVENT_VERSION,
    }


# ---------------------------------------------------------------------------
# CG-08-08  Relative pin
#   NOT: a harmless alignment, equal or less valuable rear target without
#        special significance, or a sound unpinning move proving no
#        constraint
#
# This algorithm was written for CG-08-23 and measured against the
# independent labels: 4.7% of 300 xRayAttack puzzles, against 3.50% of
# arbitrary real decisions. It is not an x-ray. It is this row, whose
# own fire column reads "moving an attacked front piece off a slider's
# line exposes a more important rear non-king target to a meaningful
# loss", and its two refusals supply the conditions the first draft was
# missing: STRICTLY more valuable, and the constraint must bite.
# ---------------------------------------------------------------------------

def _relative_pin(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    me = ctx.board.turn
    after = ctx.after_board
    rays = tef.xray_through(after, ctx.move.to_square, me)
    if not rays:
        return None
    before = set(tef.xray_through(ctx.board, ctx.move.from_square, me))
    usable = []
    for blocker_sq, rear_sq in rays:
        if (blocker_sq, rear_sq) in before:
            continue              # the ray was already there
        blocker = after.piece_at(blocker_sq)
        rear = after.piece_at(rear_sq)
        if blocker is None or rear is None:
            continue
        if rear.piece_type == chess.KING:
            continue              # that is a pin: CG-08-07 and CG-08-08
        if (PIECE_VALUE_CP.get(blocker.piece_type, 0)
                >= PIECE_VALUE_CP.get(rear.piece_type, 0)):
            # "Equal or less valuable rear target without special
            # significance" is refused by name, so equal is out too --
            # and a BIGGER piece in front is the skewer, CG-08-09.
            continue
        if not tef.cannot_move_without_loss(ctx.after_board, blocker_sq):
            # "A sound unpinning move proving no constraint": if the
            # front piece can simply step off the line, there was no
            # pin. Measured: this is what takes the row from 3.50% of
            # real decisions to 2.54%.
            continue
        # "Blocked ray with no usable consequence": the consequence is
        # that the man in front cannot step aside, because the slider
        # behind would take what it is hiding. Proved by removing it and
        # pricing the capture with the same exhaustive prover.
        probe = after.copy(stack=False)
        probe.remove_piece_at(blocker_sq)
        probe.turn = me
        capture = chess.Move(ctx.move.to_square, rear_sq)
        if capture not in probe.legal_moves:
            continue
        gain = forced_material_gain(probe, capture)
        if gain is None or gain < MIN_TACTIC_GAIN_CP:
            continue
        usable.append({"through": chess.square_name(blocker_sq),
                       "at": chess.square_name(rear_sq),
                       "worth_cp": int(gain),
                       # 45.6% of this row's 228 fires on 13,058 real
                       # decisions have a rear piece that walks off the
                       # ray for free. Reported, not decided on: see
                       # tactic_event_facts.can_leave_the_ray.
                       "rear_can_dissolve_it": tef.can_leave_the_ray(
                           ctx.after_board, ctx.move.to_square, rear_sq)})
    if not usable:
        return None
    return {
        "mechanism": "relative_pin",
        "rays": usable,
        "squares": [r["at"] for r in usable],
        "executing_move": ctx.move.uci(),
        "prover": tef.TACTIC_EVENT_VERSION,
    }


# ---------------------------------------------------------------------------
# CG-08-23  X-ray attack
#   NOT: any collinear pieces, blocked ray with no usable consequence, or
#        relabeling a skewer as independent x-ray gain without extra
#        mechanism
# ---------------------------------------------------------------------------

def _xray_attack(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    through = tef.supported_through(ctx.board, ctx.move)
    if not through:
        return None
    # "Blocked ray with no usable consequence": the consequence is that
    # the square I am landing on is supported after their recapture, so
    # the move must actually put something there worth supporting -- a
    # capture, or a check that costs material to answer.
    target = ctx.move.to_square
    took = ctx.board.piece_at(target)
    gives_check = ctx.board.gives_check(ctx.move)
    if took is None and not gives_check:
        return None
    gain = forced_material_gain(ctx.board, ctx.move)
    return {
        "mechanism": "xray",
        "support": [{"slider": chess.square_name(a),
                     "through": chess.square_name(b)} for a, b in through],
        "on_square": chess.square_name(target),
        "took": None if took is None else chess.piece_name(took.piece_type),
        "gives_check": bool(gives_check),
        "forced_gain_cp": None if gain is None else int(gain),
        "squares": [chess.square_name(target)],
        "executing_move": ctx.move.uci(),
        "prover": tef.TACTIC_EVENT_VERSION,
    }


_ROWS = (
    ("CG-08-06", "King fork", "motif:king_fork", _king_fork),
    ("CG-08-11", "Discovered check", "motif:discovered_check",
     _discovered_check),
    ("CG-08-12", "Double check", "motif:double_check", _double_check),
    ("CG-08-19", "Interference", "motif:interference", _interference),
    ("CG-08-22", "Desperado", "motif:desperado", _desperado),
    ("CG-08-26", "Underpromotion", "motif:underpromotion", _underpromotion),
    ("CG-08-08", "Relative pin", "motif:relative_pin",
     _relative_pin),
    ("CG-08-23", "X-ray attack", "motif:xray", _xray_attack),
    ("CG-08-30", "Battery attack", "motif:battery", _battery_attack),
    ("CG-08-33", "Cross-pin", "motif:cross_pin", _cross_pin),
)

for _did, _name, _qid, _fn in _ROWS:
    register(DetectorSpec(detector_id=_did, name=_name, quality_id=_qid,
                          fn=_fn, needs=frozenset({"after_board"})))

MIN_MOTIF_GAIN_CP = MIN_TACTIC_GAIN_CP
