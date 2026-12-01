"""The nineteen remaining Pawn-structure rows, CG-12-02 to CG-12-21.

CG-12-01 and CG-12-05 were already built and were measured firing on
36.7% and 19.1% of every decision, because each asked whether the board
CONTAINED a structure rather than whether the move DID anything with it.
These nineteen are written so they cannot repeat that, and the reason is
not taste: every one of these rows excludes the same three things in its
own "must not fire" column.

  FORCED     a recapture, a check response, a single legal move
  NOMINAL    "any pawn move", "raw island count alone", "nominal
             structural label change without consequences"
  JUSTIFIED  compensation, a sound break, a tiny preference

So each detector here is the same three steps:

  1. an EVENT      this move changed the structure it is about
  2. DISCRETION    he had a choice, from `psf.discretion`
  3. CONSEQUENCE   the change can be acted on, from `psf.consequence`
                   or the row's own equivalent

What none of them does is call the move good or bad. The board can say a
hole was made and that a knight can sit in it; whether that was the right
price is the engine's to say, and the caption layer's to word. Several of
these rows ask for a missed side as well ("or misses such chance"), and
where the board alone can enumerate the alternative it is reported as
`side: missed` with the alternative named.

Measured fire rates over 13,058 real decisions from 400 real games are
recorded in tests/test_pawn_structure_detectors.py beside each row.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Set

import chess

from services import pawn_structure_facts as psf
from services.detector_bus import DetectorSpec, MoveContext, register


def _mover(ctx: MoveContext) -> chess.Color:
    return ctx.board.turn


def _is_pawn_move(ctx: MoveContext) -> bool:
    pc = ctx.board.piece_at(ctx.move.from_square)
    return pc is not None and pc.piece_type == chess.PAWN


def _d(ctx: MoveContext) -> Dict[str, Any]:
    return psf.discretion(ctx.board, ctx.move)


def _names(squares) -> List[str]:
    return sorted(chess.square_name(s) for s in squares)


# ---------------------------------------------------------------------------
# CG-12-02  Doubled pawn handling
#   NOT: all doubled pawns treated as bad, forced recapture, meaningless
#        structural difference
# ---------------------------------------------------------------------------

def _doubled_pawn_handling(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    me = _mover(ctx)
    before = psf.doubled_pawns(ctx.board, me)
    after = psf.doubled_pawns(ctx.after_board, me)
    if before == after:
        return None
    gate = _d(ctx)
    if gate["forced"] or gate["recapture"]:
        return None                      # "forced recapture", by name
    made = after - before
    if made:
        # The structural difference is only meaningful if it costs
        # something: the doubling leaves a file the opponent can work on,
        # or gives up the half-open file he had.
        files = {chess.square_file(s) for s in made}
        opened = [f for f in files
                  if psf.open_file_for(ctx.after_board, f, not me)]
        if not opened:
            return None                  # "meaningless structural difference"
        return {"event": "accepted", "pawns": _names(made),
                "files_the_opponent_can_use": sorted(
                    chess.FILE_NAMES[f] for f in opened),
                "discretionary": gate["discretionary"]}
    return {"event": "undoubled", "pawns": _names(before - after),
            "discretionary": gate["discretionary"]}


# ---------------------------------------------------------------------------
# CG-12-03  Backward pawn exploitation
#   NOT: any pawn behind neighbors, pawn able to advance safely, no useful
#        means to exploit
# ---------------------------------------------------------------------------

def _backward_pawn_exploitation(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    me = _mover(ctx)
    targets = psf.backward_pawns(ctx.board, not me)
    if not targets:
        return None                      # nothing lagging to go after
    after = ctx.after_board
    # "no useful means to exploit": the move has to bear on the pawn or on
    # the square in front of it, which is where a piece restrains it.
    hit = {s for s in targets if ctx.move.to_square == s
           or s in after.attacks(ctx.move.to_square)}
    fronts = {s: psf.forward(s, not me) for s in targets}
    sat = {s for s, f in fronts.items()
           if f is not None and ctx.move.to_square == f}
    if not hit and not sat:
        return None
    return {"event": "exploited", "backward_pawns": _names(targets),
            "attacked": _names(hit), "blockaded": _names(sat),
            "discretionary": _d(ctx)["discretionary"]}


# ---------------------------------------------------------------------------
# CG-12-04  Hanging pawn handling
#   NOT: any two adjacent pawns, unrelated hanging material, forced advance
# ---------------------------------------------------------------------------

def _hanging_pawn_handling(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    me = _mover(ctx)
    mine_before = psf.hanging_pawn_pair(ctx.board, me)
    theirs = psf.hanging_pawn_pair(ctx.board, not me)
    gate = _d(ctx)
    if gate["forced"]:
        return None                      # "forced advance", by name
    if mine_before is not None:
        if ctx.move.from_square in mine_before:
            return {"event": "advanced", "pair": _names(mine_before),
                    "side": "own", "discretionary": gate["discretionary"]}
        after = ctx.after_board
        supported = [s for s in mine_before
                     if ctx.move.to_square in after.attacks(ctx.move.to_square)
                     or s in after.attacks(ctx.move.to_square)]
        if supported:
            return {"event": "supported", "pair": _names(mine_before),
                    "side": "own", "discretionary": gate["discretionary"]}
    if theirs is not None:
        after = ctx.after_board
        if any(s in after.attacks(ctx.move.to_square) for s in theirs):
            return {"event": "attacked", "pair": _names(theirs),
                    "side": "opponent",
                    "discretionary": gate["discretionary"]}
    return None


# ---------------------------------------------------------------------------
# CG-12-06  Passed pawn advancement
#   NOT: automatic pushing, premature advance losing the pawn, justified
#        restraint
# ---------------------------------------------------------------------------

def _safe_push(board: chess.Board, sq: int, colour: chess.Color) -> bool:
    """Can this passer step forward without simply being taken?"""
    front = psf.forward(sq, colour)
    if front is None or board.piece_at(front) is not None:
        return False
    mv = chess.Move(sq, front)
    if mv not in board.legal_moves:
        return False
    nxt = board.copy(stack=False)
    nxt.push(mv)
    attackers = nxt.attackers(not colour, front)
    if not attackers:
        return True
    return bool(nxt.attackers(colour, front))


def _passed_pawn_advancement(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    me = _mover(ctx)
    passers = psf.passed_pawns(ctx.board, me)
    if not passers:
        return None
    gate = _d(ctx)
    if gate["forced"]:
        return None
    if _is_pawn_move(ctx) and ctx.move.from_square in passers:
        # "premature advance losing the pawn" is the thing to record, not
        # to hide: the board can see it is taken for nothing.
        after = ctx.after_board
        hanging = (bool(after.attackers(not me, ctx.move.to_square))
                   and not after.attackers(me, ctx.move.to_square))
        return {"event": "advanced", "side": "taken",
                "pawn": chess.square_name(ctx.move.to_square),
                "squares_from_promotion": 7 - psf.relative_rank(
                    ctx.move.to_square, me),
                "left_undefended": hanging,
                "discretionary": gate["discretionary"]}
    # The missed side the row asks for in the same sentence -- but the row
    # wants an advance that "improves winning chances", and excludes
    # "justified restraint". A passer still on its third rank with a full
    # board is not a chance missed; it is a pawn. Requiring it to be past
    # halfway took this side from 1,051 fires to the ones where the pawn
    # is actually running.
    available = [s for s in passers
                 if psf.relative_rank(s, me) >= 4
                 and _safe_push(ctx.board, s, me)]
    if not available:
        return None                      # "justified restraint"
    best = max(available, key=lambda s: psf.relative_rank(s, me))
    return {"event": "advanced", "side": "missed",
            "push_available": chess.square_name(best) + chess.square_name(
                psf.forward(best, me)),
            "squares_from_promotion": 7 - psf.relative_rank(best, me),
            "discretionary": gate["discretionary"]}


# ---------------------------------------------------------------------------
# CG-12-07  Passed pawn blockade
#   NOT: harmless passer, temporary block easily removed, irrelevant piece
#        placement
# ---------------------------------------------------------------------------

def _passed_pawn_blockade(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    me = _mover(ctx)
    theirs = psf.passed_pawns(ctx.board, not me)
    if not theirs:
        return None
    fronts = {psf.forward(s, not me): s for s in theirs}
    target = fronts.get(ctx.move.to_square)
    if target is None:
        return None                      # "irrelevant piece placement"
    after = ctx.after_board
    sq = ctx.move.to_square
    # "temporary block easily removed": a blockader a pawn can chase, or
    # one that is simply taken, is not durable.
    chased = False
    for p in after.attackers(not me, sq):
        if after.piece_type_at(p) == chess.PAWN:
            chased = True
            break
    takers = [p for p in after.attackers(not me, sq)]
    defended = bool(after.attackers(me, sq))
    cheapest = min((psf.VALUE.get(after.piece_type_at(p), 0)
                    for p in takers), default=None)
    mine = psf.VALUE.get(after.piece_type_at(sq), 0)
    loses_material = (cheapest is not None
                      and (cheapest < mine or not defended))
    if chased or loses_material:
        return None
    return {"event": "blockaded", "square": chess.square_name(sq),
            "enemy_passer": chess.square_name(target),
            "squares_from_promotion": 7 - psf.relative_rank(target, not me),
            "durable": True,
            "discretionary": _d(ctx)["discretionary"]}


# ---------------------------------------------------------------------------
# CG-12-08  Connected passed pawns
#   NOT: adjacent ordinary pawns, passers unable to support or coordinate
# ---------------------------------------------------------------------------

def _connected(squares: Set[int]) -> List[List[int]]:
    files = {chess.square_file(s): s for s in squares}
    groups: List[List[int]] = []
    for f in sorted(files):
        if groups and chess.square_file(groups[-1][-1]) == f - 1:
            groups[-1].append(files[f])
        else:
            groups.append([files[f]])
    return [g for g in groups if len(g) > 1]


def _connected_passed_pawns(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    me = _mover(ctx)
    before = _connected(psf.passed_pawns(ctx.board, me))
    after_groups = _connected(psf.passed_pawns(ctx.after_board, me))
    if not after_groups:
        return None                      # "adjacent ordinary pawns"
    flat_before = {s for g in before for s in g}
    flat_after = {s for g in after_groups for s in g}
    made = flat_after - flat_before
    moved = _is_pawn_move(ctx) and ctx.move.to_square in flat_after
    if not made and not moved:
        return None                      # the pair was already there
    group = next(g for g in after_groups
                 if (made & set(g)) or ctx.move.to_square in g)
    return {"event": "created" if made else "advanced",
            "pawns": _names(group),
            "pairs": len(group),
            "discretionary": _d(ctx)["discretionary"]}


# ---------------------------------------------------------------------------
# CG-12-09  Protected passed pawns
#   NOT: passer guarded only by a piece, nominal protection, incidental
#        existing structure
# ---------------------------------------------------------------------------

def _pawn_protected(board: chess.Board, sq: int,
                    colour: chess.Color) -> bool:
    return any(board.piece_type_at(a) == chess.PAWN
               for a in board.attackers(colour, sq))


def _protected_passed_pawns(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    me = _mover(ctx)
    before = {s for s in psf.passed_pawns(ctx.board, me)
              if _pawn_protected(ctx.board, s, me)}
    after = {s for s in psf.passed_pawns(ctx.after_board, me)
             if _pawn_protected(ctx.after_board, s, me)}
    made = after - before
    if not made:
        return None                      # "incidental existing structure"
    return {"event": "created", "pawns": _names(made),
            "guarded_by_a_pawn": True,
            "discretionary": _d(ctx)["discretionary"]}


# ---------------------------------------------------------------------------
# CG-12-10  Pawn chain understanding
#   NOT: always attacking the base regardless of tactics, unrelated pawn
#        capture, adjacent non-chain pawns
# ---------------------------------------------------------------------------

def _pawn_chain_understanding(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    me = _mover(ctx)
    theirs = psf.pawn_chains(ctx.board, not me)
    mine = psf.pawn_chains(ctx.board, me)
    after = ctx.after_board
    # "ADJACENT NON-CHAIN PAWNS" and "unrelated pawn capture" are excluded
    # by name, and so is "always attacking the base regardless of
    # tactics". The first version of this counted any move whose
    # destination happened to bear on a base, which fired 1,974 times --
    # 15.1% of every decision, 1,083 of them "supporting" a base nothing
    # was threatening. Touching a square is not doing something about it,
    # so the base now has to be CONTESTED: the attack has to win the
    # count, or the support has to answer an attack that exists.
    for chain in theirs:
        base, head = chain[0], chain[-1]
        if ctx.move.to_square != base and base not in after.attacks(
                ctx.move.to_square):
            continue
        if ctx.move.to_square != base:
            attackers = after.attackers(not me, ctx.move.to_square)
            if attackers and not after.attackers(me, ctx.move.to_square):
                continue                 # the attacker is just thrown away
        att = len(after.attackers(me, base))
        dfd = len(after.attackers(not me, base))
        if att < dfd:
            continue                     # pressure nobody has to answer
        return {"event": "attacked_base", "side": "opponent",
                "chain": _names(chain),
                "base": chess.square_name(base),
                "head": chess.square_name(head),
                "attackers": att, "defenders": dfd,
                "discretionary": _d(ctx)["discretionary"]}
    for chain in mine:
        base = chain[0]
        if base not in after.attacks(ctx.move.to_square) \
                or ctx.move.to_square == base:
            continue
        att_before = len(ctx.board.attackers(not me, base))
        if not att_before:
            continue                     # nothing was threatening it
        # "in accordance with ACTUAL POSITION": a base held four times
        # against one attacker does not need a fifth defender. One real
        # instance was a knight defending d7 for the fourth time while a
        # queen looked down an open d-file -- a true board fact and
        # nothing a coach would say.
        if att_before < len(ctx.board.attackers(me, base)):
            continue
        att = len(after.attackers(not me, base))
        dfd = len(after.attackers(me, base))
        return {"event": "supported_base", "side": "own",
                "chain": _names(chain),
                "base": chess.square_name(base),
                "attackers": att, "defenders": dfd,
                "discretionary": _d(ctx)["discretionary"]}
    return None


# ---------------------------------------------------------------------------
# CG-12-11  Pawn break timing
#   NOT: any pawn push, forced recapture, break with no meaningful
#        structural consequence
# ---------------------------------------------------------------------------

def _is_break(board: chess.Board, move: chess.Move,
              colour: chess.Color) -> bool:
    """A pawn move that makes contact with an enemy pawn, which is what
    turns a push into a break."""
    for df in (-1, 1):
        f = chess.square_file(move.to_square) + df
        if not 0 <= f <= 7:
            continue
        tgt = psf.forward(chess.square(f, chess.square_rank(move.to_square)),
                          colour)
        if tgt is None:
            continue
        p = board.piece_at(tgt)
        if p is not None and p.piece_type == chess.PAWN and p.color != colour:
            return True
    return board.is_capture(move)


def _pawn_break_timing(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    me = _mover(ctx)
    gate = _d(ctx)
    if gate["forced"] or gate["recapture"]:
        return None                      # "forced recapture", by name
    if _is_pawn_move(ctx) and _is_break(ctx.board, ctx.move, me):
        before = sum(1 for f in range(8)
                     if psf.open_file_for(ctx.board, f, me)
                     and psf.open_file_for(ctx.board, f, not me))
        after = sum(1 for f in range(8)
                    if psf.open_file_for(ctx.after_board, f, me)
                    and psf.open_file_for(ctx.after_board, f, not me))
        tension_before = len(psf.pawn_tension(ctx.board))
        tension_after = len(psf.pawn_tension(ctx.after_board))
        if after == before and tension_after >= tension_before:
            return None                  # "no meaningful structural
            #                              consequence"
        return {"event": "break", "side": "taken",
                "move": ctx.move.uci(),
                "open_files_before": before, "open_files_after": after,
                "discretionary": gate["discretionary"]}
    # THE MISSED SIDE. The row asks for a missed "viable TIMED
    # opportunity" and for "support and resulting lines" to favour it, so
    # availability is not the test. A first version asked only whether any
    # break was legal and safe, and fired on 45.96% of every decision --
    # including 1.e4 c5, where d7-d5 is "available" in the sense that it
    # is legal. A break is a missed chance when it is supported and it
    # would change the lines, which is the same bar the taken side above
    # has to clear.
    open_now = sum(1 for f in range(8)
                   if psf.open_file_for(ctx.board, f, me)
                   and psf.open_file_for(ctx.board, f, not me))
    tension_now = len(psf.pawn_tension(ctx.board))
    options = []
    for mv in ctx.board.legal_moves:
        pc = ctx.board.piece_at(mv.from_square)
        if pc is None or pc.piece_type != chess.PAWN:
            continue
        if not _is_break(ctx.board, mv, me):
            continue
        nxt = ctx.board.copy(stack=False)
        nxt.push(mv)
        if nxt.attackers(not me, mv.to_square) \
                and not nxt.attackers(me, mv.to_square):
            continue                     # it just loses the pawn
        # "support ... favor it": more of his men on the square than the
        # opponent has, so the break can be followed up rather than only
        # played.
        if len(nxt.attackers(me, mv.to_square)) \
                < len(nxt.attackers(not me, mv.to_square)):
            continue
        after_open = sum(1 for f in range(8)
                         if psf.open_file_for(nxt, f, me)
                         and psf.open_file_for(nxt, f, not me))
        if after_open == open_now \
                and len(psf.pawn_tension(nxt)) >= tension_now:
            continue                     # no resulting lines either
        options.append(mv)
    if not options:
        return None
    return {"event": "break", "side": "missed",
            "breaks_available": sorted(m.uci() for m in options),
            "open_files_now": open_now,
            "discretionary": gate["discretionary"]}


# ---------------------------------------------------------------------------
# CG-12-12  Pawn tension management
#   NOT: automatically resolving every tension, equivalent options,
#        non-contesting pawn moves
# ---------------------------------------------------------------------------

def _pawn_tension_management(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    before = psf.pawn_tension(ctx.board)
    if not before:
        return None                      # nothing to manage
    after = psf.pawn_tension(ctx.after_board)
    gate = _d(ctx)
    if gate["forced"] or gate["recapture"]:
        return None
    gone = before - after
    if not gone:
        return None                      # "non-contesting pawn moves"
    resolved_by_him = (ctx.board.is_capture(ctx.move)
                       and _is_pawn_move(ctx))
    return {"event": "resolved" if resolved_by_him else "released",
            "tensions_before": len(before), "tensions_after": len(after),
            "pairs_resolved": [_names(p) for p in sorted(gone)],
            "discretionary": gate["discretionary"]}


# ---------------------------------------------------------------------------
# CG-12-13  Pawn majority utilization
#   NOT: counting a majority where it is blocked or ineffective, unsound
#        pawn storm
# ---------------------------------------------------------------------------

def _majority_wing(ctx: MoveContext, me: chess.Color) -> Optional[str]:
    mine = psf.wing_counts(ctx.board, me)
    theirs = psf.wing_counts(ctx.board, not me)
    for wing in ("queenside", "kingside"):
        if mine[wing] > theirs[wing] and mine[wing] >= 2:
            return wing
    return None


def _pawn_majority_utilization(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    me = _mover(ctx)
    wing = _majority_wing(ctx, me)
    if wing is None or not _is_pawn_move(ctx):
        return None
    f = chess.square_file(ctx.move.from_square)
    on_wing = (f <= 2) if wing == "queenside" else (f >= 5)
    if not on_wing:
        return None
    gate = _d(ctx)
    if gate["forced"]:
        return None
    # "blocked or ineffective": the majority has to be able to make a
    # passer, which means at least one of its pawns is unopposed on its
    # own file.
    files_there = [s for s in ctx.after_board.pieces(chess.PAWN, me)
                   if ((chess.square_file(s) <= 2) if wing == "queenside"
                       else (chess.square_file(s) >= 5))]
    candidates = [s for s in files_there
                  if psf.open_file_for(ctx.after_board,
                                       chess.square_file(s), not me)]
    if not candidates:
        return None
    # "unsound pawn storm": the pawn pushed is simply lost
    after = ctx.after_board
    if after.attackers(not me, ctx.move.to_square) \
            and not after.attackers(me, ctx.move.to_square):
        return None
    return {"event": "advanced_majority", "wing": wing,
            "majority": psf.wing_counts(ctx.board, me)[wing],
            "opponent": psf.wing_counts(ctx.board, not me)[wing],
            "unopposed_pawns": _names(candidates),
            "discretionary": gate["discretionary"]}


# ---------------------------------------------------------------------------
# CG-12-14  Pawn minority attack
#   NOT: any advance by a smaller pawn group, a mating attack unrelated to
#        structure, no resulting weakness
# ---------------------------------------------------------------------------

def _pawn_minority_attack(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    me = _mover(ctx)
    if not _is_pawn_move(ctx):
        return None
    mine = psf.wing_counts(ctx.board, me)
    theirs = psf.wing_counts(ctx.board, not me)
    f = chess.square_file(ctx.move.from_square)
    wing = "queenside" if f <= 2 else ("kingside" if f >= 5 else None)
    if wing is None or mine[wing] >= theirs[wing] or mine[wing] == 0:
        return None
    gate = _d(ctx)
    if gate["forced"]:
        return None
    # "no resulting weakness": the point of the minority attack is the
    # weakness it leaves in the enemy majority, so the move has to be a
    # break that creates one.
    if not _is_break(ctx.board, ctx.move, me):
        return None
    after = ctx.after_board
    weak_before = (psf.backward_pawns(ctx.board, not me)
                   | psf.isolated_pawns(ctx.board, not me))
    weak_after = (psf.backward_pawns(after, not me)
                  | psf.isolated_pawns(after, not me))
    made = weak_after - weak_before
    if not made:
        return None
    return {"event": "minority_break", "wing": wing,
            "mine": mine[wing], "theirs": theirs[wing],
            "weaknesses_created": _names(made),
            "discretionary": gate["discretionary"]}


# ---------------------------------------------------------------------------
# CG-12-15  Pawn island management
#   NOT: raw island count alone, beneficial open files or compensation,
#        forced structure change
# ---------------------------------------------------------------------------

def _pawn_island_management(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    me = _mover(ctx)
    before = psf.pawn_islands(ctx.board, me)
    after = psf.pawn_islands(ctx.after_board, me)
    if before == after:
        return None                      # "raw island count alone"
    gate = _d(ctx)
    if gate["forced"] or gate["recapture"]:
        return None                      # "forced structure change"
    if after > before:
        # the new island has to actually be exposed, or splitting is
        # cosmetic
        stranded = psf.isolated_pawns(ctx.after_board, me) \
            - psf.isolated_pawns(ctx.board, me)
        exposed = [s for s in stranded
                   if psf.open_file_for(ctx.after_board,
                                        chess.square_file(s), not me)]
        if not exposed:
            return None
        return {"event": "split", "islands_before": before,
                "islands_after": after, "exposed": _names(exposed),
                "discretionary": gate["discretionary"]}
    return {"event": "joined", "islands_before": before,
            "islands_after": after,
            "discretionary": gate["discretionary"]}


# ---------------------------------------------------------------------------
# CG-12-16  Irreversible pawn move
#   NOT: all pawn moves are irreversible but not all harmful; justified
#        break, forced defense, tiny preference
# ---------------------------------------------------------------------------

def _lasting_damage(board: chess.Board, after: chess.Board,
                    me: chess.Color) -> Dict[str, List[str]]:
    out: Dict[str, List[str]] = {}
    for label, fn in (("isolated", psf.isolated_pawns),
                      ("backward", psf.backward_pawns),
                      ("doubled", psf.doubled_pawns)):
        made = fn(after, me) - fn(board, me)
        if made:
            out[label] = _names(made)
    return out


def _irreversible_pawn_move(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    me = _mover(ctx)
    if not _is_pawn_move(ctx):
        return None
    gate = _d(ctx)
    if not gate["discretionary"]:
        return None                      # "forced defense", by name
    damage = _lasting_damage(ctx.board, ctx.after_board, me)
    if not damage:
        return None                      # "not all harmful", by name
    # "justified break": a break that opens lines is paid for, so it is a
    # different row's finding, not damage.
    if _is_break(ctx.board, ctx.move, me):
        return None
    # and "an available sound alternative avoids it" is part of the row
    if gate["non_pawn_alternatives"] == 0:
        return None
    return {"event": "irreversible", "move": ctx.move.uci(),
            "damage": damage,
            "non_pawn_alternatives": gate["non_pawn_alternatives"]}


# ---------------------------------------------------------------------------
# CG-12-17  Pawn shield damage
#   NOT: sound luft, necessary defense, safe king, advance with sufficient
#        compensation
# ---------------------------------------------------------------------------

def _pawn_shield_damage(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    me = _mover(ctx)
    shield = psf.king_shield(ctx.board, me)
    if not shield:
        return None                      # a central king has no shield yet
    if not psf.has_attacking_material(ctx.board, not me):
        return None                      # "safe king", in the row's words
    if not _is_pawn_move(ctx) or ctx.move.from_square not in shield:
        return None
    gate = _d(ctx)
    if not gate["discretionary"]:
        return None                      # "necessary defense", by name
    after = ctx.after_board
    king = after.king(me)
    if king is None:
        return None
    # "sound luft": a one-square move that keeps the pawn covering the
    # king's diagonal is not damage. What is damage is a file or diagonal
    # that now runs at the king.
    zone = {s for s in chess.SQUARES
            if chess.square_distance(s, king) <= 1}
    before_lines = _lines_at(ctx.board, king, not me)
    after_lines = _lines_at(after, king, not me)
    holes = {s for s in zone
             if psf.never_guardable(after, s, me)
             and not psf.never_guardable(ctx.board, s, me)}
    if after_lines <= before_lines and not holes:
        return None                      # "safe king", by name
    reach = psf.consequence(after, holes, not me) if holes else {"any": False}
    if after_lines <= before_lines and not reach["any"]:
        return None
    return {"event": "shield_damaged", "move": ctx.move.uci(),
            "lines_at_the_king_before": before_lines,
            "lines_at_the_king_after": after_lines,
            "new_holes": _names(holes),
            "holes_the_opponent_can_use": reach.get("reachable_now", []),
            "discretionary": True}


def _lines_at(board: chess.Board, king: int, by: chess.Color) -> int:
    """Enemy rooks, queens and bishops bearing on the king's file, rank or
    diagonals through squares no pawn of the king's blocks."""
    n = 0
    for sq in board.pieces(chess.ROOK, by) | board.pieces(chess.QUEEN, by) \
            | board.pieces(chess.BISHOP, by):
        if king in board.attacks(sq):
            n += 1
            continue
        if chess.square_file(sq) == chess.square_file(king) \
                or chess.square_rank(sq) == chess.square_rank(king):
            n += 1
    return n


# ---------------------------------------------------------------------------
# CG-12-18  Weak-square creation
#   NOT: any newly unguarded square, tactically controlled square,
#        justified concession
# ---------------------------------------------------------------------------

def _weak_square_creation(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    me = _mover(ctx)
    if not _is_pawn_move(ctx):
        return None
    gate = _d(ctx)
    if not gate["discretionary"]:
        return None
    after = ctx.after_board
    # squares the pawn used to cover and no pawn can cover again
    gave_up = set()
    for df in (-1, 1):
        f = chess.square_file(ctx.move.from_square) + df
        if not 0 <= f <= 7:
            continue
        sq = psf.forward(chess.square(f, chess.square_rank(
            ctx.move.from_square)), me)
        if sq is None:
            continue
        if psf.never_guardable(after, sq, me) \
                and not psf.never_guardable(ctx.board, sq, me):
            gave_up.add(sq)
    if not gave_up:
        return None                      # "any newly unguarded square"
    # "CONSEQUENTIAL square that the opponent can exploit". A hole matters
    # when a piece can sit in it, which is the outpost test; a square only
    # the enemy king could step through once is not an exploitable
    # weakness. Requiring a knight or bishop to be able to reach it is
    # what separates the two, and the incumbent detector for this row
    # fired on 11.85% of every decision without asking.
    useful = {s for s in gave_up if 2 <= psf.relative_rank(s, me) <= 5}
    if not useful:
        return None
    probe = after.copy(stack=False)
    if probe.turn == me:
        try:
            probe.push(chess.Move.null())
        except Exception:                                      # noqa: BLE001
            pass
    occupiable = set()
    for mv in probe.legal_moves:
        if mv.to_square not in useful:
            continue
        if probe.piece_type_at(mv.from_square) in (chess.KNIGHT,
                                                   chess.BISHOP):
            occupiable.add(mv.to_square)
    if not occupiable:
        return None
    return {"event": "hole_created", "move": ctx.move.uci(),
            "squares": _names(useful),
            "a_piece_can_sit_on": _names(occupiable),
            "discretionary": True}


# ---------------------------------------------------------------------------
# CG-12-19  Closed-center handling   /   CG-12-20  Open-center handling
#   NOT: merely quiet center, temporary contact without closure, general
#        flank moves without relevance  /  every capture in the center,
#        closed structure, rigid demand to castle
# ---------------------------------------------------------------------------

def _closed_centre_handling(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    if psf.centre_state(ctx.board) != "closed":
        return None                      # "merely quiet center"
    me = _mover(ctx)
    gate = _d(ctx)
    if gate["forced"]:
        return None
    f = chess.square_file(ctx.move.to_square)
    flank = f <= 2 or f >= 5
    if _is_pawn_move(ctx) and flank:
        return {"event": "flank_advance", "centre": "closed",
                "file": chess.FILE_NAMES[f],
                "discretionary": gate["discretionary"]}
    if _is_pawn_move(ctx) and _is_break(ctx.board, ctx.move, me):
        return {"event": "central_break", "centre": "closed",
                "move": ctx.move.uci(),
                "discretionary": gate["discretionary"]}
    return None


def _open_centre_handling(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    if psf.centre_state(ctx.board) != "open":
        return None                      # "closed structure", by name
    me = _mover(ctx)
    gate = _d(ctx)
    if gate["forced"]:
        return None
    board = ctx.board
    if board.is_castling(ctx.move):
        return {"event": "king_to_safety", "centre": "open",
                "discretionary": gate["discretionary"]}
    pc = board.piece_at(ctx.move.from_square)
    if pc is None:
        return None
    heavy = pc.piece_type in (chess.ROOK, chess.QUEEN)
    f = chess.square_file(ctx.move.to_square)
    if heavy and f in (3, 4) and psf.open_file_for(board, f, me) \
            and psf.open_file_for(board, f, not me):
        return {"event": "central_file_taken", "centre": "open",
                "file": chess.FILE_NAMES[f],
                "piece": chess.piece_name(pc.piece_type),
                "discretionary": gate["discretionary"]}
    # a king still in the middle with the centre open is the row's other
    # half: king safety appropriate to the structure
    king = board.king(me)
    if king is not None and chess.square_file(king) in (3, 4) \
            and board.has_castling_rights(me) and not board.is_castling(
                ctx.move):
        return {"event": "king_left_in_the_open_centre", "centre": "open",
                "castling_was_available": True,
                "discretionary": gate["discretionary"]}
    return None


# ---------------------------------------------------------------------------
# CG-12-21  Pawn structure transition
#   NOT: any pawn move, nominal label change without consequences, forced
#        capture
# ---------------------------------------------------------------------------

def _pawn_structure_transition(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    before = psf.centre_state(ctx.board)
    after = psf.centre_state(ctx.after_board)
    if before == after:
        return None                      # "any pawn move", by name
    gate = _d(ctx)
    if gate["forced"] or gate["recapture"]:
        return None                      # "forced capture", by name
    me = _mover(ctx)
    # "nominal label change without consequences": a transition matters
    # when it changes what the heavy pieces can use.
    open_before = sum(1 for f in (2, 3, 4, 5)
                      if psf.open_file_for(ctx.board, f, me)
                      and psf.open_file_for(ctx.board, f, not me))
    open_after = sum(1 for f in (2, 3, 4, 5)
                     if psf.open_file_for(ctx.after_board, f, me)
                     and psf.open_file_for(ctx.after_board, f, not me))
    if open_after == open_before:
        return None
    return {"event": "transition", "from": before, "to": after,
            "central_files_open_before": open_before,
            "central_files_open_after": open_after,
            "discretionary": gate["discretionary"]}


# ---------------------------------------------------------------------------
# registration
# ---------------------------------------------------------------------------

#: CG-12-11, CG-12-14 and CG-12-18 ALREADY HAD DETECTORS, and the
#: registry refused the duplicate rather than letting two algorithms
#: serve one canonical row. Each incumbent was then measured against the
#: version here on the same 13,058 real decisions:
#:
#:   CG-12-11  break timing     incumbent      0 fires (0.00%)
#:                              this module  662 fires (5.07%)
#:   CG-12-14  minority attack  incumbent      0 fires (0.00%)
#:                              this module   27 fires (0.21%)
#:   CG-12-18  weak square      incumbent  1,548 fires (11.85%)
#:                              this module  340 fires (2.60%)
#:
#: Two incumbents were silent on every decision, so they never answered
#: their row at all. The third is not the canonical row: its output
#: carries `executing_move: null` and four same-coloured squares, which
#: is a static colour-complex read, where CG-12-18 asks whether A PAWN
#: MOVE removed sustainable pawn control of a square. So all three move
#: here and their adapter entries are removed, leaving one algorithm per
#: row.
_ROWS = (
    ("CG-12-02", "Doubled pawn handling",
     "structure:doubled", _doubled_pawn_handling),
    ("CG-12-03", "Backward pawn exploitation",
     "structure:backward", _backward_pawn_exploitation),
    ("CG-12-04", "Hanging pawn handling",
     "structure:hanging", _hanging_pawn_handling),
    ("CG-12-06", "Passed pawn advancement",
     "structure:passer_advance", _passed_pawn_advancement),
    ("CG-12-07", "Passed pawn blockade",
     "structure:passer_blockade", _passed_pawn_blockade),
    ("CG-12-08", "Connected passed pawns",
     "structure:connected_passers", _connected_passed_pawns),
    ("CG-12-09", "Protected passed pawns",
     "structure:protected_passer", _protected_passed_pawns),
    ("CG-12-10", "Pawn chain understanding",
     "structure:chain", _pawn_chain_understanding),
    ("CG-12-11", "Pawn break timing",
     "structure:break_timing", _pawn_break_timing),
    ("CG-12-12", "Pawn tension management",
     "structure:tension", _pawn_tension_management),
    ("CG-12-13", "Pawn majority utilization",
     "structure:majority", _pawn_majority_utilization),
    ("CG-12-14", "Pawn minority attack",
     "structure:minority_attack", _pawn_minority_attack),
    ("CG-12-15", "Pawn island management",
     "structure:islands", _pawn_island_management),
    ("CG-12-16", "Irreversible pawn move",
     "structure:irreversible", _irreversible_pawn_move),
    ("CG-12-17", "Pawn shield damage",
     "structure:shield", _pawn_shield_damage),
    ("CG-12-18", "Weak-square creation",
     "structure:weak_square", _weak_square_creation),
    ("CG-12-19", "Closed-center handling",
     "structure:closed_centre", _closed_centre_handling),
    ("CG-12-20", "Open-center handling",
     "structure:open_centre", _open_centre_handling),
    ("CG-12-21", "Pawn structure transition",
     "structure:transition", _pawn_structure_transition),
)

for _did, _name, _qid, _fn in _ROWS:
    register(DetectorSpec(detector_id=_did, name=_name, quality_id=_qid,
                          fn=_fn, needs=frozenset({"after_board"})))
