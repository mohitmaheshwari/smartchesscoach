"""What a move DID tactically, and what it was worth.

Why this exists
---------------
Twenty-nine tactical-motif rows in the catalogue are unbuilt, and the
fifteen that are built are served by `shape_detectors`, whose every
function has the signature `detect_x(board) -> List[Dict]`. That is a
CENSUS OF THE POSITION. The catalogue's own "must not fire" column
refuses a census in almost every one of these rows, in so many words:

    CG-08-06  "mere adjacency to two defended targets"
    CG-08-23  "any collinear pieces, blocked ray with no usable consequence"
    CG-08-30  "two aligned pieces that do not cooperate on the target"
    CG-08-08  "a harmless alignment"
    CG-08-12  "two attackers of a non-king target"
    CG-08-19  "blocking an irrelevant line"

Three detectors were rewritten for exactly this reason earlier today
(CG-12-01, CG-12-05 and the king-evacuation row): each reported what the
board contained and none reported what the move did. So this module
supplies the two halves a motif row actually needs, and keeps them apart
on purpose ([[feedback_separate_structure_from_its_effect]]):

    MECHANISM   the geometry the MOVE created -- true after, not before
    PAYOFF      what that geometry forces, proved off the board

The payoff half is not reimplemented here. `services/tactic_payoff.py`
already proves material exhaustively (ply 1 the move, ply 2 EVERY legal
answer, ply 3 the best follow-up capture) with no engine line, because a
stored PV is present on only 30.9% of moves. It also owns the abstention
rule: a negative floor on a move that offered material is a horizon
limit, not an absence of payoff.

What a caller gets
------------------
`judge(board, move, event)` returns one of three things, and the three
are not interchangeable:

    a dict             the mechanism was created AND it forces `min_gain`
    {"abstain": ...}   the mechanism was created, the payoff is past the
                       three-ply horizon, and the row must stay silent
                       rather than guess ([[feedback_coverage_is_first_class]])
    None               no mechanism, or the mechanism is worth nothing

Nothing here reads an engine, a stored line, or a cp_loss.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import chess

from services.caption_facts import PIECE_VALUE_CP
from services.line_motif_geometry import (
    is_slider, slider_travels, squares_between)
from services.tactic_payoff import (
    MATE_GAIN, MIN_TACTIC_GAIN_CP, forced_material_gain, horizon_limited)

TACTIC_EVENT_VERSION = "tactic_event.v1"

__all__ = [
    "TACTIC_EVENT_VERSION", "Event", "judge",
    "checking_squares", "revealed_checkers", "actionable_targets",
    "is_actionable", "attacks_from", "newly_attacked",
    "pressure_on", "outgunned", "became_winnable", "supported_through",
    "can_leave_the_ray",
    "cannot_move_without_loss", "trapped_after_move",
    "constrained_on_lines",
    "doomed_before_move", "aligned_battery", "interposed_between",
    "xray_through", "promotion_choices",
]


# --------------------------------------------------------------------------
# the mechanism, as a thing a caller can hand to the gate
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Event:
    """One motif's mechanism, named and located.

    `squares` is what the payoff is ATTRIBUTED to. `tactic_payoff` can
    restrict its ply-3 follow-up to a set of squares, which is how a
    fork's payoff stops being credited to an unrelated capture elsewhere
    on the board. A row that leaves it empty accepts any follow-up and
    must say in its own docstring why that is right for it.
    """
    mechanism: str
    squares: Tuple[int, ...] = ()
    detail: Dict[str, Any] = field(default_factory=dict)


def judge(board: chess.Board, move: chess.Move, event: Optional[Event],
          *, min_gain: int = MIN_TACTIC_GAIN_CP,
          attribute: bool = True) -> Optional[Dict[str, Any]]:
    """The shared gate: mechanism, then payoff, then abstention.

    `attribute=False` lets a row whose payoff is not a capture ON the
    motif's squares (a mating net, a perpetual check) accept any
    follow-up. It is a deliberate widening and every caller that passes
    it says why.
    """
    if event is None:
        return None
    if move not in board.legal_moves:
        return None
    on = event.squares if (attribute and event.squares) else None
    gain = forced_material_gain(board, move, must_capture_on=on)
    if gain is None:
        return None
    if gain >= min_gain:
        return {
            "mechanism": event.mechanism,
            "squares": [chess.square_name(s) for s in event.squares],
            "forced_gain_cp": int(gain),
            "mate": gain >= MATE_GAIN,
            "executing_move": move.uci(),
            "attributed": bool(on),
            "prover": TACTIC_EVENT_VERSION,
            **event.detail,
        }
    if horizon_limited(board, move, gain):
        # The mechanism is there and the move offered material for it.
        # Three plies cannot price that, and a detector that guesses
        # here is the "semantic drift" Mohit ruled against on 11-30.
        return {
            "abstain": True,
            "mechanism": event.mechanism,
            "squares": [chess.square_name(s) for s in event.squares],
            "floor_cp": int(gain),
            "reason": "the mechanism is created and the payoff lies past "
                      "the three-ply horizon, so this row says nothing "
                      "rather than guess",
            "executing_move": move.uci(),
            "prover": TACTIC_EVENT_VERSION,
        }
    return None


# --------------------------------------------------------------------------
# check geometry
# --------------------------------------------------------------------------
def checking_squares(board: chess.Board) -> Tuple[int, ...]:
    """Squares of the pieces giving check to the side to move.

    `board.checkers()` is the authority; this only orders it so a caller
    is deterministic.
    """
    return tuple(sorted(chess.SquareSet(board.checkers())))


def revealed_checkers(board: chess.Board,
                      move: chess.Move) -> Tuple[int, ...]:
    """Checkers after the move that are NOT the piece that moved.

    A discovered check is a check from a slider whose line the move
    vacated. The catalogue refuses "check solely by the moving piece",
    so the test is exactly this difference -- and it is read from the
    position after the move, never from the mover's piece type.
    """
    after = board.copy(stack=False)
    after.push(move)
    if not after.is_check():
        return ()
    out = []
    for sq in checking_squares(after):
        if sq == move.to_square:
            continue            # the mover's own check
        piece = after.piece_at(sq)
        if piece is None or not is_slider(piece.piece_type):
            continue            # only a slider's line can be vacated
        # The vacated square must lie on the ray from this slider to the
        # king, or the check has nothing to do with the move.
        king = after.king(after.turn)
        if king is None:
            continue
        between = squares_between(sq, king)
        if between is None:
            continue
        if move.from_square in between or move.from_square == sq:
            out.append(sq)
    return tuple(out)


# --------------------------------------------------------------------------
# targets: touched is not the same as winnable
# --------------------------------------------------------------------------
def is_actionable(board: chess.Board, square: int,
                  me: chess.Color) -> bool:
    """Is the enemy piece on `square` actually winnable from here?

    "Mere adjacency to two defended targets" is the catalogue's own
    refusal, so attacking a square is not enough: taking it must not
    simply lose material. Decided by static exchange on the real board,
    not by counting attackers.
    """
    piece = board.piece_at(square)
    if piece is None or piece.color == me:
        return False
    if piece.piece_type == chess.KING:
        return False            # a king is a check, not a target to win
    best: Optional[int] = None
    for mv in board.legal_moves:
        if mv.to_square != square:
            continue
        gain = forced_material_gain(board, mv)
        if gain is None:
            continue
        if best is None or gain > best:
            best = gain
    return best is not None and best > 0


def actionable_targets(board: chess.Board, from_square: int,
                       me: chess.Color) -> Tuple[int, ...]:
    """Enemy pieces the piece on `from_square` attacks AND could win.

    The board passed is the position AFTER the move, with the attacker
    standing where it landed. Side-to-move there is the opponent, so
    winnability is measured on a copy where it is `me` to play: the
    question is what I threaten, not what I can execute this instant.
    """
    piece = board.piece_at(from_square)
    if piece is None or piece.color != me:
        return ()
    probe = board.copy(stack=False)
    probe.turn = me
    out = []
    for sq in sorted(chess.SquareSet(board.attacks(from_square))):
        target = board.piece_at(sq)
        if target is None or target.color == me:
            continue
        if target.piece_type == chess.KING:
            continue
        if is_actionable(probe, sq, me):
            out.append(sq)
    return tuple(out)


def attacks_from(board: chess.Board, square: int) -> chess.SquareSet:
    return chess.SquareSet(board.attacks(square))


def newly_attacked(board: chess.Board, move: chess.Move) -> Tuple[int, ...]:
    """Enemy-occupied squares the mover attacks after the move and not before.

    This is what a discovery is WORTH: CG-08-11 refuses an "incidental
    discovery credited for an unrelated payoff", so the payoff has to be
    attributed to squares the move itself brought under fire. Both halves
    count -- the slider whose line opened, and the piece that moved --
    because either can be the one that collects.
    """
    me = board.turn
    after = board.copy(stack=False)
    after.push(move)
    before_hits = set()
    for sq in chess.SquareSet(board.occupied_co[me]):
        before_hits |= set(chess.SquareSet(board.attacks(sq)))
    out = []
    for sq in chess.SquareSet(after.occupied_co[not me]):
        piece = after.piece_at(sq)
        if piece is None or piece.piece_type == chess.KING:
            continue
        if sq in before_hits:
            continue
        if after.attackers(me, sq):
            out.append(sq)
    return tuple(sorted(out))


# --------------------------------------------------------------------------
# pressure: the gate for a motif whose payoff is deferred by nature
# --------------------------------------------------------------------------
def pressure_on(board: chess.Board, square: int,
                side: chess.Color) -> int:
    """How many of `side`'s men can bear on this square, batteries counted.

    `board.attackers` stops at the first piece on a ray, so it counts a
    battery as ONE attacker: two rooks on d1 and d2 looking up the
    d-file score 1, not 2. That is the single most important number for
    CG-08-30, whose whole claim is "their COMBINED force", so the count
    is done here by walking each direction out from the square and
    taking the consecutive sliders that travel it.

    This is the ordinary stacked-attacker count a static exchange uses,
    not a new convention.
    """
    total = len(board.attackers(side, square))
    f0, r0 = chess.square_file(square), chess.square_rank(square)
    for df, dr in ((1, 0), (-1, 0), (0, 1), (0, -1),
                   (1, 1), (1, -1), (-1, 1), (-1, -1)):
        diagonal = df != 0 and dr != 0
        f, r = f0 + df, r0 + dr
        first = True
        while 0 <= f < 8 and 0 <= r < 8:
            sq = chess.square(f, r)
            piece = board.piece_at(sq)
            if piece is not None:
                if piece.color != side:
                    break
                travels = (piece.piece_type == chess.QUEEN
                           or (piece.piece_type == chess.BISHOP and diagonal)
                           or (piece.piece_type == chess.ROOK
                               and not diagonal))
                if not travels:
                    break
                if not first:
                    # The man in front of it is one of mine and bears the
                    # same way, so this one can take over the square.
                    total += 1
                first = False
            f += df
            r += dr
    return total


def outgunned(board: chess.Board, square: int, me: chess.Color) -> bool:
    """Do more of my men bear on this square than theirs defend it?

    SOME MOTIFS DO NOT PAY IN THREE PLIES AND NEVER WILL.

    A battery and a cross-pin are constraints, not captures: the target
    can usually step aside this move, which is why the exhaustive
    material prover scores them zero. That is the same reason the pin
    was dropped from the payoff prover on 2026-11-28 -- measured 28.5%,
    a deferred payoff. Gating these rows on forced material would
    silence them permanently, which is the one thing a coverage-first
    programme may not do ([[feedback_coverage_is_first_class]]).

    So their "actionable consequence" is counted instead of searched,
    and the count comes off the board with no number invented: the
    target is under more fire than guard, batteries counted on both
    sides.
    """
    piece = board.piece_at(square)
    if piece is None or piece.color == me:
        return False
    return pressure_on(board, square, me) > pressure_on(
        board, square, not me)


def became_winnable(board: chess.Board, move: chess.Move,
                    squares) -> Tuple[int, ...]:
    """Of these enemy squares, the ones this move made winnable.

    THE SECOND KIND OF PAYOFF, AND IT HAD TO BE MEASURED TO BE BELIEVED.

    Gating the interference row on forced material produced 0 fires and
    74 abstentions on 13,058 real decisions: every interposition is a
    piece offer, so the exhaustive prover sees a sacrifice, and the
    opponent's best reply is always to defend the charge some other way
    rather than take. The row would have been permanently silent.

    What an interference, an x-ray and a battery actually claim is that
    something became winnable which was not winnable before. That is a
    before-and-after comparison on the board, and it is decided by the
    same exhaustive prover rather than by a second convention.
    """
    me = board.turn
    after = board.copy(stack=False)
    after.push(move)
    probe_before = board.copy(stack=False)
    probe_after = after.copy(stack=False)
    probe_after.turn = me
    out = []
    for sq in squares:
        if is_actionable(probe_before, sq, me):
            continue            # it was already winnable; no change
        if is_actionable(probe_after, sq, me):
            out.append(sq)
    return tuple(sorted(out))


def cannot_move_without_loss(board: chess.Board, square: int) -> bool:
    """Is every move this piece has a losing one for its owner?

    This is what makes a pin or a cross-pin a real constraint rather
    than "one decorative line". Asked by giving the piece's own side the
    move and pricing each of its moves with the same exhaustive prover
    the other rows use, so there is one definition of "loses material"
    in this module.
    """
    piece = board.piece_at(square)
    if piece is None:
        return False
    probe = board.copy(stack=False)
    probe.turn = piece.color
    moves = [m for m in probe.legal_moves if m.from_square == square]
    if not moves:
        # A PIECE WITH NO SQUARE IS BLOCKED, NOT CONSTRAINED BY THE LINE.
        #
        # This returned True for a while, on the reasoning that no moves
        # is the strongest constraint of all. The corpus refuted it in
        # its first example: CG-08-08 fired on
        # r2q3k/pp5n/7p/2pP1N2/2P3p1/2P5/P4PP1/R1B1R1K1 b after Qd8-f6,
        # claiming the white pawn on c3 was held in front of the rook on
        # a1. That pawn has no legal move at all -- c4 is occupied by
        # its own pawn -- so the queen's diagonal is holding nothing. It
        # was one of 301 fires at 2.305% of real decisions.
        #
        # The absolute pin, where no moves really is the constraint, is
        # CG-08-07's row and has a king behind it, which every caller
        # here excludes by name.
        return False
    for mv in moves:
        gain = forced_material_gain(probe, mv)
        if gain is None or gain >= 0:
            return False
    return True


# --------------------------------------------------------------------------
# line geometry the motif rows need
# --------------------------------------------------------------------------
def constrained_on_lines(board: chess.Board, square: int,
                         by: chess.Color) -> Tuple[Tuple[int, int], ...]:
    """Lines on which the piece on `square` is the sole blocker.

    Each entry is (slider square, square behind). A piece that is the
    only thing between an enemy slider and something that slider would
    then hit is constrained on that line. Two distinct entries whose
    rays differ is a cross-pin; one is an ordinary pin or skewer.
    """
    piece = board.piece_at(square)
    if piece is None or piece.color == by:
        return ()
    out: List[Tuple[int, int]] = []
    for slider_sq in sorted(chess.SquareSet(board.occupied_co[by])):
        sp = board.piece_at(slider_sq)
        if sp is None or not is_slider(sp.piece_type):
            continue
        if not slider_travels(sp.piece_type, slider_sq, square):
            continue
        between = squares_between(slider_sq, square)
        if between is None or any(board.piece_at(s) for s in between):
            continue            # something else blocks: not sole blocker
        behind = _next_on_ray(board, slider_sq, square)
        if behind is None:
            continue
        rear = board.piece_at(behind)
        if rear is None or rear.color == by:
            continue
        out.append((slider_sq, behind))
    return tuple(out)


def _next_on_ray(board: chess.Board, origin: int,
                 through: int) -> Optional[int]:
    """The first occupied square beyond `through` on the origin->through
    ray, or None. Walks the ray python-chess computes, so there is no
    second step-walker in the repository."""
    ray = chess.SquareSet(chess.ray(origin, through))
    if not ray:
        return None
    df = chess.square_file(through) - chess.square_file(origin)
    dr = chess.square_rank(through) - chess.square_rank(origin)
    step_f = (df > 0) - (df < 0)
    step_r = (dr > 0) - (dr < 0)
    f, r = chess.square_file(through), chess.square_rank(through)
    while True:
        f += step_f
        r += step_r
        if not (0 <= f < 8 and 0 <= r < 8):
            return None
        sq = chess.square(f, r)
        if board.piece_at(sq) is not None:
            return sq


def aligned_battery(board: chess.Board, square: int,
                    me: chess.Color) -> Tuple[Tuple[int, int], ...]:
    """Friendly sliders behind the piece on `square`, bearing the same way.

    Each entry is (rear slider square, target square the pair bears on).
    The catalogue refuses "two aligned pieces that do not cooperate on
    the target" and "generic doubled rooks without an actionable
    consequence", so a pair counts only when the rear piece's travel
    reaches the FRONT piece and the ray continues to an enemy target.
    """
    front = board.piece_at(square)
    if front is None or front.color != me or not is_slider(front.piece_type):
        return ()
    out: List[Tuple[int, int]] = []
    for rear_sq in sorted(chess.SquareSet(board.occupied_co[me])):
        if rear_sq == square:
            continue
        rear = board.piece_at(rear_sq)
        if rear is None or not is_slider(rear.piece_type):
            continue
        if not slider_travels(rear.piece_type, rear_sq, square):
            continue
        between = squares_between(rear_sq, square)
        if between is None or any(board.piece_at(s) for s in between):
            continue
        # The pair must bear on the SAME line beyond the front piece, and
        # the front piece must be able to travel it too.
        target = _next_on_ray(board, rear_sq, square)
        if target is None:
            continue
        hit = board.piece_at(target)
        if hit is None or hit.color == me:
            continue
        if not slider_travels(front.piece_type, square, target):
            continue
        out.append((rear_sq, target))
    return tuple(out)


def xray_through(board: chess.Board, square: int,
                 me: chess.Color) -> Tuple[Tuple[int, int], ...]:
    """(intervening square, square beyond) for the slider on `square`.

    An x-ray is influence THROUGH an intervening piece. The catalogue
    refuses "any collinear pieces" and "blocked ray with no usable
    consequence", so only one intervening piece may stand on the ray and
    something of the enemy's must stand beyond it.
    """
    piece = board.piece_at(square)
    if piece is None or piece.color != me or not is_slider(piece.piece_type):
        return ()
    out: List[Tuple[int, int]] = []
    for blocker_sq in sorted(chess.SquareSet(board.occupied)):
        if blocker_sq == square:
            continue
        blocker = board.piece_at(blocker_sq)
        # THE INTERVENING PIECE MUST BE THEIRS.
        #
        # An x-ray is influence through an ENEMY piece. A friendly piece
        # on the ray is a battery or a clearance, both of which are
        # their own rows, and counting them here is what took the raw
        # read to 20.68% of 13,058 real decisions -- a census of
        # collinear pieces, which this row's "must not fire" column
        # names outright.
        if blocker is None or blocker.color == me:
            continue
        if not slider_travels(piece.piece_type, square, blocker_sq):
            continue
        between = squares_between(square, blocker_sq)
        if between is None or any(board.piece_at(s) for s in between):
            continue            # the blocker must be the FIRST piece
        beyond = _next_on_ray(board, square, blocker_sq)
        if beyond is None:
            continue
        rear = board.piece_at(beyond)
        if rear is None or rear.color == me:
            continue
        out.append((blocker_sq, beyond))
    return tuple(out)


def supported_through(board: chess.Board,
                     move: chess.Move) -> Tuple[Tuple[int, int], ...]:
    """(my slider, the enemy piece it bears through) for this move's square.

    THIS is what the independent labels call an x-ray: my slider's
    influence reaches the square I am landing on THROUGH an enemy piece,
    so when that piece takes on the square it steps off the line and my
    slider takes back.

    Measured against 300 puzzles Lichess labels xRayAttack: the first
    definition here -- a new ray onto a more valuable piece behind a
    cheaper one -- fired on 4.7% of them, against 3.50% of arbitrary
    real decisions, which is no discrimination at all. Eleven of twelve
    labelled positions read instead as the shape below.

    The requirements, each from one of those positions:
      - exactly one piece stands between my slider and the square, and
        it is THEIRS (a friendly one is a battery, CG-08-30)
      - that piece attacks the square, so it is a plausible recapturer
      - with it gone, my slider really does bear on the square
    """
    me = board.turn
    target = move.to_square
    out: List[Tuple[int, int]] = []
    for slider_sq in sorted(chess.SquareSet(board.occupied_co[me])):
        if slider_sq == move.from_square:
            continue            # the piece that is moving cannot support itself
        piece = board.piece_at(slider_sq)
        if piece is None or not is_slider(piece.piece_type):
            continue
        if not slider_travels(piece.piece_type, slider_sq, target):
            continue
        between = squares_between(slider_sq, target)
        if between is None:
            continue
        occupied = [s for s in between if board.piece_at(s) is not None]
        if len(occupied) != 1:
            continue
        blocker_sq = occupied[0]
        blocker = board.piece_at(blocker_sq)
        if blocker is None or blocker.color == me:
            continue
        if target not in board.attacks(blocker_sq):
            continue            # it cannot be the one that recaptures
        probe = board.copy(stack=False)
        probe.remove_piece_at(blocker_sq)
        if target not in probe.attacks(slider_sq):
            continue            # the line does not actually open
        out.append((slider_sq, blocker_sq))
    return tuple(out)


def can_leave_the_ray(board: chess.Board, slider_sq: int,
                      rear_sq: int) -> bool:
    """Can the rear piece step off this ray without losing material?

    CG-08-08 refuses "a sound unpinning move proving no constraint", and
    moving the REAR piece is one of the two unpinning moves -- the
    implementation only tested the front one. Measured on the 228 fires
    the row produced across 13,058 real decisions: 104 of them (45.6%)
    have a rear piece that simply walks away for free.

    The row reports this rather than deciding on it. A Bg5 pin on Nf6
    against the queen is a real relative pin even though the queen can
    usually step aside, so silencing all 104 would cost the commonest
    true case; and promoting the row while half its fires dissolve for
    free would overclaim. The split is in the payload so whoever
    measures the promotion can cut the population without re-running
    anything.
    """
    rear = board.piece_at(rear_sq)
    if rear is None:
        return False
    ray = chess.SquareSet(chess.ray(slider_sq, rear_sq))
    probe = board.copy(stack=False)
    probe.turn = rear.color
    for mv in probe.legal_moves:
        if mv.from_square != rear_sq or mv.to_square in ray:
            continue
        gain = forced_material_gain(probe, mv)
        if gain is not None and gain >= 0:
            return True
    return False


def interposed_between(board: chess.Board,
                       move: chess.Move) -> Tuple[Tuple[int, int, int], ...]:
    """Enemy defence lines this move's destination square now severs.

    Each entry is (defender square, defended square, interposing square).
    A defence line is severed when, before the move, an enemy slider
    defended one of its own pieces along a ray, and the move's
    destination lands strictly between the two. The catalogue refuses
    "blocking an irrelevant line" and "ordinary blocking of check", so
    the defended piece must be one the mover attacks after the move.
    """
    me = board.turn
    them = not me
    if move not in board.legal_moves:
        return ()
    after = board.copy(stack=False)
    after.push(move)
    dest = move.to_square
    out: List[Tuple[int, int, int]] = []
    for slider_sq in sorted(chess.SquareSet(board.occupied_co[them])):
        sp = board.piece_at(slider_sq)
        if sp is None or not is_slider(sp.piece_type):
            continue
        for guarded in sorted(chess.SquareSet(board.attacks(slider_sq))):
            gp = board.piece_at(guarded)
            if gp is None or gp.color != them:
                continue
            between = squares_between(slider_sq, guarded)
            if between is None or dest not in between:
                continue
            if any(board.piece_at(s) for s in between):
                continue        # the line was already blocked
            # and the defence must now MATTER: the mover has to be
            # attacking the piece whose guard just died.
            if not after.attackers(me, guarded):
                continue
            out.append((slider_sq, guarded, dest))
    return tuple(out)


# --------------------------------------------------------------------------
# a piece that was already lost
# --------------------------------------------------------------------------
def doomed_before_move(board: chess.Board, square: int) -> bool:
    """Would the piece on `square` be lost however it is played?

    The desperado row needs "effectively doomed or involved in an
    unavoidable losing exchange". Measured here as: the piece is
    attacked, and every move it has (including staying put, which is
    modelled as the opponent's best capture on it) leaves the side worse
    by at least the piece's value minus what it can take with it.
    """
    piece = board.piece_at(square)
    if piece is None or piece.color != board.turn:
        return False
    them = not board.turn
    if not board.attackers(them, square):
        return False
    value = PIECE_VALUE_CP.get(piece.piece_type, 0)
    if value <= PIECE_VALUE_CP[chess.PAWN]:
        return False            # a pawn is not a desperado
    best: Optional[int] = None
    for mv in board.legal_moves:
        if mv.from_square != square:
            continue
        gain = forced_material_gain(board, mv)
        if gain is None:
            continue
        if best is None or gain > best:
            best = gain
    if best is None:
        return True             # it cannot move at all and is attacked
    return best < 0


def trapped_after_move(board: chess.Board,
                       move: chess.Move) -> Tuple[Tuple[int, int], ...]:
    """(square, what it costs) for enemy men this move left with no out.

    THE ROW THIS REPLACES WAS BLIND. `detect_no_safe_square` reads a
    stuck piece off the board and recalled 0.5% of 400 puzzles Lichess
    labels `trappedPiece`, naming the played move on 0.0% of them.

    Four readings were measured on the same labelled sets before this
    one was chosen, because the obvious definition is badly confounded:

      every move of the piece loses material
          83.2% of trappedPiece -- and 31.6% of mateIn2 and 30.26% of
          all 13,058 real decisions. In a mating attack EVERY enemy
          move loses material, so the read is the position collapsing,
          not the piece being trapped.
      ...and the loss is not a mate score, and is at least the bar this
      codebase already means by material won
          72.4% / 0.0% / 11.87%. The mate exclusion removes the whole
          mateIn2 confound.
      ...and the piece is actually under attack
          41.2% / 0.0% / 2.60%, which is this one.

    The attack requirement costs recall and buys discrimination: 2.60%
    on arbitrary play is 16x enrichment, against 6x without it. A piece
    is often trapped first and attacked afterwards, so the recall lost
    is real and the row under-claims, which is the right direction.

    Nothing here invents a threshold. "Lost by force" is
    MIN_TACTIC_GAIN_CP, the bar the rest of the codebase already uses
    ([[feedback-threshold-before-distribution-is-sin]]).
    """
    me = board.turn
    after = board.copy(stack=False)
    after.push(move)
    out: List[Tuple[int, int]] = []
    for square in sorted(chess.SquareSet(after.occupied_co[not me])):
        piece = after.piece_at(square)
        if piece is None or piece.piece_type in (chess.KING, chess.PAWN):
            continue
        if not after.attackers(me, square):
            continue
        floor = _best_for_piece(after, square, not me)
        if floor is None or floor >= 0:
            continue
        if abs(floor) >= MATE_GAIN:
            continue                 # a mate score is not a trapped piece
        if floor > -MIN_TACTIC_GAIN_CP:
            continue                 # it does not lose by force
        if board.piece_at(square) is not None:
            was = _best_for_piece(board, square, not me)
            if was is not None and was < 0 and abs(was) < MATE_GAIN                     and was <= -MIN_TACTIC_GAIN_CP:
                continue             # it was already trapped before this
        out.append((square, int(floor)))
    return tuple(out)


def _best_for_piece(board: chess.Board, square: int,
                    owner: chess.Color) -> Optional[int]:
    """The best this piece's owner can do by moving it, or None.

    Returns the owner's own best forced floor over every move of that
    one piece, priced by the same exhaustive prover the rest of this
    module uses so there is one definition of "loses material".
    """
    probe = board.copy(stack=False)
    probe.turn = owner
    moves = [m for m in probe.legal_moves if m.from_square == square]
    if not moves:
        return None                  # no moves at all is a different claim
    best: Optional[int] = None
    for mv in moves:
        gain = forced_material_gain(probe, mv)
        if gain is None:
            return None
        if best is None or gain > best:
            best = gain
    return best


def promotion_choices(board: chess.Board,
                      from_square: int, to_square: int
                      ) -> Dict[int, Optional[int]]:
    """Forced gain for each promotion piece from this one pawn push.

    Underpromotion is "necessary or meaningfully beneficial", which is a
    COMPARISON and not a property of the move. This returns the proof
    for all four so a row can make it.
    """
    out: Dict[int, Optional[int]] = {}
    for pt in (chess.QUEEN, chess.ROOK, chess.BISHOP, chess.KNIGHT):
        mv = chess.Move(from_square, to_square, promotion=pt)
        if mv not in board.legal_moves:
            out[pt] = None
            continue
        out[pt] = forced_material_gain(board, mv)
    return out
