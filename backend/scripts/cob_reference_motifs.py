"""INDEPENDENT reference prover for fork / pin / skewer, by CONSEQUENCE.

Why this file exists, and why it may not import from `services.`
-----------------------------------------------------------------
The 2026-12-04 ruling: "The reference cannot consume the verdict of the
production detector being tested", and "Do not mark a detector validated
because its implementation agrees with another implementation of the same
unvalidated predicate."

cob_base_positions.py (committed 8a556217a) violated both. It proved each
base position with `services.fork_puzzle_proof.verify_created_fork` and
`services.aligned_tactic_puzzle_proof.verify_created_alignment` -- and
those are not neutral referees:

  * detector_quality.py:235-243 grants the production fork row its grade
    with "100% precision against verify_created_fork over 12,476 moves".
    The detector's grade was EARNED by agreeing with that function.
  * detector_adapters.py:118 and opportunity_gate.py:143 call
    verify_created_alignment -- it IS the live production path.

So this module derives the same three motifs by a DIFFERENT MECHANISM and
imports nothing from the application.

Mechanism: consequence, not geometry
------------------------------------
Production proves the motif geometrically: an attack map from the landing
square (fork), or a first-two-blockers ray walk (pin/skewer). This module
never walks a ray and never reads an attack map. It asks what the board
DOES, by mutating it and generating legal moves:

  fork    the moved piece can legally capture two or more enemy units worth
          a knight or more (or gives check), AND -- under EVERY legal
          opponent reply -- the mover can still take one of those SAME
          units and come out ahead on material.
  pin     remove the front unit from the board; if that makes a more
          valuable rear unit capturable when it was not before, the front
          unit was holding the line. Value(rear) > value(front).
  skewer  the mirror: the front unit is the valuable one and is capturable
          now; after it moves, the rear unit becomes capturable.

Material is settled by an exhaustive full-width material minimax to a
declared depth (no engine, no cp_loss, no evaluation function beyond the
piece count). Provenance is therefore EXACT_BOUNDED_OBJECTIVE, and the
bound is stated in the output, not implied.

Shared python-chess move generation is permitted by ruling C; the
assumptions and state reconstruction here are independent, and the
edge-case fixtures live in cob_reference_fixtures.py.
"""
from __future__ import annotations

import chess
from typing import Dict, List, Optional, Tuple

# Own table. Deliberately not services.caption_facts.PIECE_VALUE_CP.
VALUE = {
    chess.PAWN: 100,
    chess.KNIGHT: 320,
    chess.BISHOP: 330,
    chess.ROOK: 500,
    chess.QUEEN: 900,
    chess.KING: 10000,
}
PAWN = VALUE[chess.PAWN]
MINOR = VALUE[chess.KNIGHT]

# The declared bound. ply 1 = mover, 2 = any opponent reply, 3 = mover,
# 4 = any opponent reply. Full width, material only.
SEARCH_DEPTH = 4
PROOF_SCOPE = "EXACT_BOUNDED_OBJECTIVE"
BOUND_NOTE = ("full-width material minimax, depth %d plies, no engine and "
              "no evaluation beyond the piece count" % SEARCH_DEPTH)


def material(board: chess.Board, side: chess.Color) -> int:
    """Raw material balance for `side`, kings excluded."""
    total = 0
    for piece_type, value in VALUE.items():
        if piece_type == chess.KING:
            continue
        total += value * len(board.pieces(piece_type, side))
        total -= value * len(board.pieces(piece_type, not side))
    return total


def _minimax(board: chess.Board, side: chess.Color, depth: int,
             alpha: int, beta: int) -> int:
    """Full-width material minimax from `side`'s point of view.

    Mate is worth more than any material, and is reported as such rather
    than being folded into a pawn count -- a mated side has lost whatever
    its pieces are nominally worth.
    """
    if board.is_checkmate():
        return -100000 if board.turn == side else 100000
    if depth == 0 or board.is_stalemate() or board.is_insufficient_material():
        return material(board, side)
    maximizing = board.turn == side
    if maximizing:
        best = -10 ** 9
        for move in board.legal_moves:
            board.push(move)
            score = _minimax(board, side, depth - 1, alpha, beta)
            board.pop()
            if score > best:
                best = score
            if best > alpha:
                alpha = best
            if alpha >= beta:
                break
        return best
    best = 10 ** 9
    for move in board.legal_moves:
        board.push(move)
        score = _minimax(board, side, depth - 1, alpha, beta)
        board.pop()
        if score < best:
            best = score
        if best < beta:
            beta = best
        if alpha >= beta:
            break
    return best


def move_value(board: chess.Board, move: chess.Move,
               depth: int = SEARCH_DEPTH) -> int:
    """What this move is worth in material, at the declared bound."""
    side = board.turn
    board.push(move)
    try:
        return _minimax(board, side, depth - 1, -10 ** 9, 10 ** 9)
    finally:
        board.pop()


def _legal_captures_from(board: chess.Board, square: int) -> Dict[int, int]:
    """Squares the piece on `square` can LEGALLY capture -> captured value.

    Legal generation, not an attack map. A pinned piece attacks nothing it
    cannot actually take, and that difference is the point: production
    reads `board.attacks(to_square)`, which does not know about pins.
    """
    out: Dict[int, int] = {}
    for move in board.legal_moves:
        if move.from_square != square or not board.is_capture(move):
            continue
        victim = board.piece_at(move.to_square)
        if victim is None:          # en passant
            out[move.to_square] = PAWN
            continue
        out[move.to_square] = VALUE[victim.piece_type]
    return out


def _can_capture_on(board: chess.Board, side: chess.Color,
                    square: int) -> bool:
    """Could `side`, if it were to move, legally capture on `square`?

    The king is the one unit this cannot be asked about by generating
    moves: a king is never captured, so no legal move ever targets it, and
    a removal test built only on legal captures reports that NOTHING is
    ever shielding a king. That silently refuses every pin and skewer
    against the king -- which is most of them. Fixture
    "Bb5 pins the c6 knight to the king on e8" caught this.

    So for a king the question becomes "is it attacked", which is a rule of
    chess (check), not an implementation choice. Every other unit is still
    settled by legal capture generation, which is what keeps this mechanism
    distinct from production's ray walk.
    """
    piece = board.piece_at(square)
    if piece is None:
        return False
    if piece.piece_type == chess.KING:
        return board.is_attacked_by(side, square)
    probe = board.copy(stack=False)
    if probe.turn != side:
        probe.turn = side
        probe.ep_square = None
    for move in probe.legal_moves:
        if move.to_square == square:
            return True
    return False


# --------------------------------------------------------------------------
# fork
# --------------------------------------------------------------------------
def reference_fork(board_before: chess.Board,
                   move: chess.Move) -> Optional[dict]:
    """Does `move` create a fork, and does the fork win anything?

    The two judgments ruling A demands, kept apart here as they already
    were for pin, skewer and free material:

      mechanism_truth   the moved piece can legally take two or more units
                        worth a minor or more, or one such unit while the
                        king is in check. A fact about the board.
      wins_material     for EVERY legal opponent reply, the mover still
                        ends at least a pawn ahead at the declared bound.

    This function used to return None whenever the second failed, which
    collapsed the two into one boolean -- the exact collapse ruling A
    forbids, and it had two consequences. It hid real-but-worthless forks
    (the double attack IS there; it just gets answered), and it made every
    caller that asks "is a fork available" unable to see them. It also
    silently emptied the fork family of the counterfactual benchmark:
    cob_variants requires both judgments as separate fields, so with
    `wins_material` never set, 40 of 40 fork puzzles were rejected.

    None now means only one thing: there is no double attack here.
    """
    side = board_before.turn
    if move not in board_before.legal_moves:
        return None
    after = board_before.copy(stack=False)
    after.push(move)

    hits = _legal_captures_from(
        after.copy(stack=False) if after.turn == side else _as_mover(after, side),
        move.to_square,
    )
    targets = {sq: val for sq, val in hits.items() if val >= MINOR}
    in_check = after.is_check()
    if len(targets) < 2 and not (in_check and len(targets) >= 1):
        return None

    # Second judgment: does any reply escape? Opponent is to move on
    # `after`. A failure here is now reported, not swallowed.
    baseline = material(board_before, side)
    exhaustive = True
    if after.is_checkmate():
        worst = 100000
    elif not list(after.legal_moves):
        # Stalemate. The double attack was real; material is moot, and
        # calling it a win would be wrong.
        worst = baseline
    else:
        replies = list(after.legal_moves)
        worst = 10 ** 9
        for reply in replies:
            after.push(reply)
            score = _minimax(after, side, SEARCH_DEPTH - 2, -10 ** 9, 10 ** 9)
            after.pop()
            worst = min(worst, score)
            # One refutation is enough. This MUST be measured against the
            # starting balance, not against a bare pawn: `worst` is an
            # absolute material balance, so comparing it to PAWN broke out
            # of the loop on the first reply in every position where the
            # mover was already behind -- and then credited the fork with
            # whatever that untested first reply happened to allow.
            # Fixture "the forking knight is simply taken" caught it: the
            # prover never looked at axb6 and reported +180.
            if worst - baseline < PAWN:
                # The scan stops here, so `worst` is now only an UPPER
                # bound on the true guarantee, not the guarantee itself.
                exhaustive = False
                break
    guaranteed = worst - baseline
    return {
        "motif": "fork",
        "mechanism": "legal_double_capture",
        "mechanism_truth": True,
        "fork_square": chess.square_name(move.to_square),
        "targets": sorted(chess.square_name(s) for s in targets),
        "gives_check": in_check,
        "guaranteed_material_cp": guaranteed,
        "material_at_bound_cp": guaranteed,
        "wins_material": guaranteed >= PAWN,
        # Honesty about the early exit: when the fork is refuted the loop
        # stops at the first refutation, so the figure above is an upper
        # bound. Quoting it as "the fork wins N" would be wrong.
        "material_figure_is_exhaustive": exhaustive,
        "proof_scope": PROOF_SCOPE,
        "bound": BOUND_NOTE,
    }


def _as_mover(board: chess.Board, side: chess.Color) -> chess.Board:
    probe = board.copy(stack=False)
    if probe.turn != side:
        probe.turn = side
        probe.ep_square = None
    return probe


# --------------------------------------------------------------------------
# pin / skewer
# --------------------------------------------------------------------------
def _alignments_by_removal(board: chess.Board,
                           side: chess.Color) -> List[dict]:
    """Find pins and skewers by REMOVING the front unit, not by ray walking.

    For each enemy unit F: lift it off the board and ask whether some enemy
    unit R became capturable by `side` that was not capturable before. If so,
    F was standing in the way of R. value(R) vs value(F) names which motif
    it is.
    """
    out: List[dict] = []
    enemy = not side
    occupied = [sq for sq in chess.SQUARES
                if (p := board.piece_at(sq)) and p.color == enemy]
    before = {sq: _can_capture_on(board, side, sq) for sq in occupied}
    for front in occupied:
        front_piece = board.piece_at(front)
        # The king IS allowed to be the front unit. Skipping it here -- on
        # the reasoning that nothing can be pinned to something behind a
        # king -- silently refused every skewer, because a king in front is
        # the canonical skewer: it must step aside and the unit behind it
        # falls. Fixture "rook check skewers the king" caught this. Pins
        # need no special case: `rear_value > front_value` cannot hold
        # against a king's 10000, so a king-front pin is impossible by
        # value alone.
        lifted = board.copy(stack=False)
        lifted.remove_piece_at(front)
        for rear in occupied:
            if rear == front or before.get(rear):
                continue
            rear_piece = board.piece_at(rear)
            if not _can_capture_on(lifted, side, rear):
                continue
            fv = VALUE[front_piece.piece_type]
            rv = VALUE[rear_piece.piece_type]
            if rv > fv:
                kind = "pin"
            elif fv > rv:
                kind = "skewer"
            else:
                continue                  # equal value: neither motif
            if kind == "skewer" and not before.get(front):
                # A skewer means the valuable FRONT unit is under attack now
                # and must move, exposing the one behind it. If the front
                # unit is not even attacked, nothing forces the issue.
                continue
            out.append({
                "kind": kind,
                "front_square": chess.square_name(front),
                "rear_square": chess.square_name(rear),
                "front_piece": chess.piece_name(front_piece.piece_type),
                "rear_piece": chess.piece_name(rear_piece.piece_type),
                "front_value_cp": fv,
                "rear_value_cp": rv,
            })
    return out


def reference_alignment(board_before: chess.Board, move: chess.Move,
                        kind: str) -> Optional[dict]:
    """Does `move` CREATE a pin / skewer, proved by removal not by ray?"""
    wanted = str(kind).strip().lower()
    if wanted not in ("pin", "skewer"):
        return None
    side = board_before.turn
    if move not in board_before.legal_moves:
        return None
    before = {(a["front_square"], a["rear_square"])
              for a in _alignments_by_removal(board_before, side)}
    after = board_before.copy(stack=False)
    after.push(move)
    created = [
        a for a in _alignments_by_removal(_as_mover(after, side), side)
        if a["kind"] == wanted
        and (a["front_square"], a["rear_square"]) not in before
    ]
    if not created:
        return None
    best = dict(max(created, key=lambda a: a["rear_value_cp"]))

    # Ruling A: "Separate two reference judgments: 1. Mechanism truth --
    # the named tactic genuinely exists and produces the claimed
    # attributable consequence. 2. Decision consequence -- the alternative
    # move unnecessarily forfeits the relevant available benefit."
    #
    # The removal test above settles MECHANISM only: the front unit really
    # is holding the line, which is a fact about the board. Whether the
    # line is worth anything is a separate question, and collapsing the two
    # into one boolean is what made `Bxc3` look like a pin -- the b2 pawn
    # genuinely does stand in front of the a1 rook, and bxc3 still simply
    # wins the bishop.
    baseline = material(board_before, side)
    best.update({
        "motif": wanted,
        "mechanism": "front_unit_removal_changes_capture_availability",
        "mechanism_truth": True,
        "material_at_bound_cp": move_value(board_before, move) - baseline,
        "proof_scope": PROOF_SCOPE,
        "bound": BOUND_NOTE,
    })
    best["wins_material"] = best["material_at_bound_cp"] >= PAWN
    return best


def reference_standing_alignment(board: chess.Board, side: chess.Color,
                                 kind: str) -> List[dict]:
    """Alignments already on the board before the mover moves."""
    wanted = str(kind).strip().lower()
    return [a for a in _alignments_by_removal(_as_mover(board, side), side)
            if a["kind"] == wanted]


# --------------------------------------------------------------------------
# mate -- ruling A's first named starter family
# --------------------------------------------------------------------------
# Forced mate inside a declared ply bound is game-theoretic truth, not an
# evaluation: there is no score to calibrate and no threshold to pick. So it
# carries ruling C's EXACT_GAME_THEORETIC grade rather than the bounded
# objective one -- but ONLY inside the bound. Outside it the reference says
# nothing, which is why the bound is published with every verdict.
#
# The bound is 3 plies (mover, any reply, mover) = "mate in 2". Full-width
# search does not prune, so 5 plies is ~30^5 nodes in python-chess and was
# measured too slow to run over hundreds of positions. Mate in 3 and longer
# therefore resolve to None here. That is an abstention, not a denial, and
# the base-position selector restricts the mate family to the themes this
# bound can actually settle.
MATE_PLIES = 3
MATE_SCOPE = "EXACT_GAME_THEORETIC"
MATE_BOUND_NOTE = ("exhaustive full-width forced-mate search, %d plies, no "
                   "engine; longer mates are UNRESOLVED, not refuted"
                   % MATE_PLIES)


def _mate_distance(board: chess.Board, side: chess.Color,
                   plies: int) -> Optional[int]:
    """Plies in which `side` can FORCE mate, or None inside this bound.

    None means "not provable within `plies`", never "impossible".
    """
    if board.is_checkmate():
        # The mated side is the one with no move. If that is `side`, `side`
        # is the victim and has forced nothing.
        return 0 if board.turn != side else None
    if plies <= 0:
        return None
    if board.turn == side:
        best = None
        for move in board.legal_moves:
            board.push(move)
            got = _mate_distance(board, side, plies - 1)
            board.pop()
            if got is not None and (best is None or got + 1 < best):
                best = got + 1
        return best
    replies = list(board.legal_moves)
    if not replies:
        return None                  # stalemate is not mate
    worst = 0
    for reply in replies:
        board.push(reply)
        got = _mate_distance(board, side, plies - 1)
        board.pop()
        if got is None:
            return None              # one escape is enough
        worst = max(worst, got + 1)
    return worst


def reference_mate(board_before: chess.Board,
                   move: chess.Move) -> Optional[dict]:
    """Does `move` force mate inside the declared ply bound?"""
    side = board_before.turn
    if move not in board_before.legal_moves:
        return None
    after = board_before.copy(stack=False)
    after.push(move)
    distance = _mate_distance(after, side, MATE_PLIES - 1)
    if distance is None:
        return None
    return {
        "motif": "mate",
        "mechanism": "exhaustive_forced_mate_search",
        "mechanism_truth": True,
        "mate_in_plies": distance + 1,
        # Mate IS the consequence; there is no separate material question to
        # settle, so the two judgments coincide here and both are recorded
        # rather than one being inferred from the other.
        "wins_material": True,
        "proof_scope": MATE_SCOPE,
        "bound": MATE_BOUND_NOTE,
    }


def reference_standing_mate(board: chess.Board,
                            side: chess.Color) -> Optional[dict]:
    """Is a forced mate already available to `side` before it moves?"""
    probe = _as_mover(board, side)
    distance = _mate_distance(probe, side, MATE_PLIES)
    if distance is None:
        return None
    return {"motif": "mate", "mate_in_plies": distance,
            "proof_scope": MATE_SCOPE, "bound": MATE_BOUND_NOTE}


# --------------------------------------------------------------------------
# free material -- ruling A's second named starter family
# --------------------------------------------------------------------------
def reference_free_material(board_before: chess.Board,
                            move: chess.Move) -> Optional[dict]:
    """Does `move` take a unit that nothing was defending?

    The two judgments stay apart, as ruling A demands:

      mechanism_truth   the captured unit was takeable and NOTHING could
                        legally recapture on that square. This is the
                        "free" claim, and it is a fact about the board.
      wins_material     the mover is still at least a pawn up at the
                        declared bound. A defended capture can still win
                        material (a good exchange) and an undefended
                        capture can still lose it (the piece was poisoned),
                        so neither judgment implies the other.

    Recapture is settled by generating the opponent's legal moves, not by
    reading a defender map -- a defender that is itself pinned cannot
    actually recapture, and that difference is the mechanism boundary
    between this module and production.
    """
    side = board_before.turn
    if move not in board_before.legal_moves:
        return None
    if not board_before.is_capture(move):
        return None
    victim = board_before.piece_at(move.to_square)
    victim_value = PAWN if victim is None else VALUE[victim.piece_type]
    victim_name = "pawn" if victim is None else chess.piece_name(
        victim.piece_type)

    after = board_before.copy(stack=False)
    after.push(move)
    recapture = any(mv.to_square == move.to_square
                    for mv in after.legal_moves if after.is_capture(mv))

    baseline = material(board_before, side)
    gain = move_value(board_before, move) - baseline
    return {
        "motif": "free_material",
        "mechanism": "capture_of_an_undefended_unit",
        "mechanism_truth": not recapture,
        "capture_square": chess.square_name(move.to_square),
        "victim": victim_name,
        "victim_value_cp": victim_value,
        "defended": recapture,
        "material_at_bound_cp": gain,
        "wins_material": gain >= PAWN,
        "proof_scope": PROOF_SCOPE,
        "bound": BOUND_NOTE,
    }


def reference_standing_free_material(board: chess.Board,
                                     side: chess.Color) -> List[dict]:
    """Undefended enemy units `side` could already take before it moves."""
    probe = _as_mover(board, side)
    out: List[dict] = []
    for move in list(probe.legal_moves):
        if not probe.is_capture(move):
            continue
        got = reference_free_material(probe, move)
        if got and got["mechanism_truth"] and got["wins_material"]:
            out.append(got)
    return out


REFERENCE = {
    "mate": reference_mate,
    "free_material": reference_free_material,
    "fork": reference_fork,
    "pin": lambda b, m: reference_alignment(b, m, "pin"),
    "skewer": lambda b, m: reference_alignment(b, m, "skewer"),
}

# Ruling A named mate, free material, fork and skewer as the starter
# families. Pin is carried along because step 1 already sampled it and it is
# the family where mechanism truth and decision consequence came apart most
# often (71 of 123 reference pins win nothing) -- the clearest evidence for
# why A demanded the two judgments be separated.
STARTER_FAMILIES = ("mate", "free_material", "fork", "skewer")
EXTRA_FAMILIES = ("pin",)
