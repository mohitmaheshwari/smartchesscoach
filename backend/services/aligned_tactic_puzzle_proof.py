"""Exact pin/skewer proof with independent ray geometry and stored payoff."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional, Sequence, Tuple

import chess

from services.caption_facts import PIECE_VALUE_CP, _aligned_pieces_evidence
from services.concept_detectors.evidence import require_nonnegative_cp_loss
from services.stored_line_verifier import parse_legal_move, replay_stored_line
from services.verified_puzzle_admission import DetectorProof, VerifierProof


ALIGNED_PROOF_VERSION = "aligned_tactic_puzzle_proof.v5"
ALIGNED_QUALITY_ID = "tactic:aligned_with_stored_payoff"
_DIAGONALS = ((1, 1), (1, -1), (-1, 1), (-1, -1))
_ORTHOGONALS = ((1, 0), (-1, 0), (0, 1), (0, -1))


@dataclass(frozen=True)
class AlignedTacticProofBundle:
    detector: DetectorProof
    verifier: VerifierProof
    quality_id: str = ALIGNED_QUALITY_ID


def _value(piece: chess.Piece) -> int:
    return (
        10_000
        if piece.piece_type == chess.KING
        else PIECE_VALUE_CP.get(piece.piece_type, 0)
    )


def _ray_alignments(
    board: chess.Board,
    color: chess.Color,
) -> Dict[Tuple[int, int], Dict[str, Any]]:
    """Independent first-two-blockers ray walk keyed by target pair."""
    found: Dict[Tuple[int, int], Dict[str, Any]] = {}
    for piece_type in (chess.BISHOP, chess.ROOK, chess.QUEEN):
        directions = (
            _DIAGONALS
            if piece_type == chess.BISHOP
            else _ORTHOGONALS
            if piece_type == chess.ROOK
            else _DIAGONALS + _ORTHOGONALS
        )
        for attacker in board.pieces(piece_type, color):
            for file_step, rank_step in directions:
                file_ = chess.square_file(attacker) + file_step
                rank_ = chess.square_rank(attacker) + rank_step
                hits = []
                while 0 <= file_ < 8 and 0 <= rank_ < 8:
                    square = chess.square(file_, rank_)
                    piece = board.piece_at(square)
                    if piece:
                        hits.append((square, piece))
                        if len(hits) == 2:
                            break
                    file_ += file_step
                    rank_ += rank_step
                if len(hits) != 2 or any(piece.color == color for _, piece in hits):
                    continue
                (front_square, front), (rear_square, rear) = hits
                front_value, rear_value = _value(front), _value(rear)
                kind = (
                    "pin" if front_value < rear_value
                    else "skewer" if front_value > rear_value
                    else None
                )
                if kind:
                    found[(front_square, rear_square)] = {
                        "kind": kind,
                        "attacker_square": attacker,
                        "front_square": front_square,
                        "rear_square": rear_square,
                        "front_piece": front.piece_type,
                        "rear_piece": rear.piece_type,
                    }
    return found


def front_can_break_alignment(
    board: chess.Board,
    attacker_square: int,
    front_square: int,
) -> bool:
    """Can the front piece simply take the attacker without losing on the swap?

    A piece is not pinned by something it can capture. Game 56b6c294,
    2026-10-21: after 13...Bxc3 the prover reported "bishop on c3 pins the b2
    pawn to the a1 rook", and the story told the player "A pin you could have
    played". White's reply was bxc3. The real idea was Bxc3 bxc3 Nxc3, a fork.
    388 of 1,457 stored missed_pin labels rested on this.

    The capture breaks the line only when it WINS material: the attacker is
    worth more than the front piece, or nothing recaptures it. Two cases stay:

      - an even trade, rook for rook or bishop for bishop. Three hand-verified
        pins in the aligned-payoff evidence packet are exactly this, and in
        each the engine's own line has the defender decline the trade because
        it loses to something else. An even trade does not make a pin false.
      - a capture that loses material: a queen in front of a defended bishop
        that skewers her CAN take it and loses herself doing so.

    And a capture that wins material still keeps the line real when it walks
    into mate in one. Packet case 3b610887: the f6 bishop can take the g5
    bishop for free, and Re8 is then mate, so the pin holds. Deeper refutations
    are not searched -- this prover stays engine-free.
    """
    front = board.piece_at(front_square)
    attacker = board.piece_at(attacker_square)
    if front is None or attacker is None or front.color == attacker.color:
        return False
    probe = board.copy(stack=False)
    if probe.turn != front.color:
        probe.turn = front.color
        probe.ep_square = None
    capture = next(
        (m for m in probe.legal_moves
         if m.from_square == front_square and m.to_square == attacker_square),
        None,
    )
    if capture is None:
        return False
    wins_material_outright = _value(attacker) > _value(front)
    probe.push(capture)
    if not wins_material_outright and probe.is_attacked_by(
            attacker.color, attacker_square):
        return False
    return not _mate_in_one(probe)


def _mate_in_one(board: chess.Board) -> bool:
    """Does the side to move have a mating move right now?"""
    for move in board.legal_moves:
        board.push(move)
        mate = board.is_checkmate()
        board.pop()
        if mate:
            return True
    return False


def verify_created_alignment(
    board_before: chess.Board,
    move: Any,
    kind: str,
) -> Optional[dict]:
    """Independently prove that a legal move creates a new pin or skewer.

    A line the front piece can break by taking the attacker is not a pin or
    skewer at all; see `front_can_break_alignment`.
    """
    wanted = str(kind or "").strip().lower()
    if wanted not in {"pin", "skewer"}:
        return None
    played = parse_legal_move(board_before, move)
    if played is None:
        return None
    color = board_before.turn
    before = _ray_alignments(board_before, color)
    after_board = board_before.copy(stack=False)
    after_board.push(played)
    after = _ray_alignments(after_board, color)
    created = [
        value
        for key, value in after.items()
        if key not in before
        and value.get("kind") == wanted
        and value.get("attacker_square") == played.to_square
        and not front_can_break_alignment(
            after_board, value["attacker_square"], value["front_square"])
    ]
    if not created:
        return None
    strongest = max(
        created,
        key=lambda item: max(
            _value(after_board.piece_at(item["front_square"])),
            _value(after_board.piece_at(item["rear_square"])),
        ),
    )
    return {
        "kind": wanted,
        "attacker_square": chess.square_name(strongest["attacker_square"]),
        "front_square": chess.square_name(strongest["front_square"]),
        "rear_square": chess.square_name(strongest["rear_square"]),
    }


def prove_created_alignment_pays_off(
    board_before: chess.Board,
    move: Any,
    continuation: Sequence[Any],
    kind: str,
) -> Optional[dict]:
    """The move creates a pin or skewer AND the stored line cashes it.

    `verify_created_alignment` proves only that pieces line up. Over 70
    accounts' own-game drills, 2026-12-08, 749 of 777 geometry skewers and
    872 of 928 geometry pins won nothing in the engine's own line -- the
    skewer the player was shown on 2026-12-07 was a queen double attack that
    won a bishop and gave the knight back. This runs the same payoff models
    the community puzzles are admitted on (`_stored_payoff`), from the board
    where the move is played. `continuation` is the line AFTER the move.
    """
    played = parse_legal_move(board_before, move)
    if played is None:
        return None
    geometry = verify_created_alignment(board_before, played, kind)
    if geometry is None:
        return None
    after = board_before.copy(stack=False)
    after.push(played)
    key = (
        chess.parse_square(geometry["front_square"]),
        chess.parse_square(geometry["rear_square"]),
    )
    alignment = _ray_alignments(after, board_before.turn).get(key)
    if alignment is None:
        return None
    return _stored_payoff(board_before, played, list(continuation or []), dict(alignment))


def _candidate_delta(
    board_before: chess.Board,
    best: chess.Move,
) -> Optional[Dict[str, Any]]:
    color = board_before.turn
    before = _aligned_pieces_evidence(board_before, color)
    before_pairs = {
        (item["front_piece_square"], item["rear_piece_square"])
        for item in before
    }
    after = board_before.copy(stack=False)
    after.push(best)
    usable = [
        item
        for item in _aligned_pieces_evidence(after, color)
        if item.get("front_value_vs_rear") in ("lower", "higher")
    ]
    created = [
        item for item in usable
        if (item["front_piece_square"], item["rear_piece_square"])
        not in before_pairs
    ]
    # Prefer an alignment this move CREATED; fall back to one already on the
    # board. You exploit a pin far more often than you invent one -- 344 of
    # 1000 Lichess `pin` puzzles at 600-1500 turn on a pin that was already
    # there, and that is the single largest block of remaining recall.
    #
    # Measured and deliberately NOT shipped on 2026-09-21, because the only
    # caption available said "<move> lines your bishop up with ...", which is
    # false of a pin that predates the move. verified_puzzle_feedback now has
    # an honest branch for creation_mode == "existing", so the restriction
    # had outlived its reason.
    candidates = created or usable
    if not candidates:
        return None
    chosen = dict(max(
        candidates,
        key=lambda item: max(
            int(item.get("front_piece_value_cp") or 0),
            int(item.get("rear_piece_value_cp") or 0),
        ),
    ))
    chosen["alignment_pre_existing"] = not created
    return chosen


def _consequence_is_proved(
    replay: Any,
    initiator: chess.Color,
) -> bool:
    """A tactic pays off in material OR in mate.

    Demanding a pawn of net material threw away every line whose payoff
    was checkmate, where the material ledger is beside the point: the
    pinned defender could not leave the line, so the mating move could
    not be answered.
    """
    if replay.checkmate and replay.checkmating_color == initiator:
        return True
    return replay.net_material_gain_cp >= PIECE_VALUE_CP[chess.PAWN]


def _payoff_uses_alignment(
    board_before: chess.Board,
    best: chess.Move,
    replay: Any,
    alignment: Dict[str, Any],
) -> Optional[dict]:
    """Payoff A: the attacker captures the target the alignment exposed."""
    board = board_before.copy(stack=False)
    initiator = board.turn
    front = alignment["front_square"]
    rear = alignment["rear_square"]
    used = False
    front_moved = False
    attacker_identity = None
    front_identity = None
    rear_identity = None
    for index, uci in enumerate(replay.replayed_uci):
        move = chess.Move.from_uci(uci)
        mover = board.turn
        is_capture = board.is_capture(move)
        if index == 0:
            board.push(move)
            attacker = board.piece_at(alignment["attacker_square"])
            front_piece = board.piece_at(front)
            rear_piece = board.piece_at(rear)
            if attacker is None or front_piece is None or rear_piece is None:
                return None
            attacker_identity = (attacker.piece_type, attacker.color)
            front_identity = (front_piece.piece_type, front_piece.color)
            rear_identity = (rear_piece.piece_type, rear_piece.color)
            continue
        if index > 0:
            if alignment["kind"] == "skewer":
                if mover != initiator and move.from_square == front:
                    front_moved = True
                elif not front_moved and move.from_square == front:
                    return None
                if move.from_square == rear:
                    return None
                if (
                    mover == initiator
                    and front_moved
                    and is_capture
                    and move.from_square == alignment["attacker_square"]
                    and move.to_square == rear
                    and board.piece_at(alignment["attacker_square"]) is not None
                    and (
                        board.piece_at(alignment["attacker_square"]).piece_type,
                        board.piece_at(alignment["attacker_square"]).color,
                    ) == attacker_identity
                    and board.piece_at(rear) is not None
                    and (
                        board.piece_at(rear).piece_type,
                        board.piece_at(rear).color,
                    ) == rear_identity
                ):
                    used = True
            elif (
                mover == initiator
                and is_capture
                and move.from_square == alignment["attacker_square"]
                and move.to_square == front
                and board.piece_at(alignment["attacker_square"]) is not None
                and (
                    board.piece_at(alignment["attacker_square"]).piece_type,
                    board.piece_at(alignment["attacker_square"]).color,
                ) == attacker_identity
                and board.piece_at(front) is not None
                and (
                    board.piece_at(front).piece_type,
                    board.piece_at(front).color,
                ) == front_identity
            ):
                used = True
            elif alignment["kind"] == "pin" and move.from_square == front:
                return None
            if move.from_square == alignment["attacker_square"] and not used:
                return None
        board.push(move)
    if not used:
        return None
    return {
        "kind": alignment["kind"],
        "creation_mode": (
            "direct"
            if alignment["attacker_square"] == best.to_square
            else "discovered"
        ),
        "attacker_piece": chess.piece_name(attacker_identity[0]),
        "attacker_square": chess.square_name(alignment["attacker_square"]),
        "front_piece": chess.piece_name(front_identity[0]),
        "front_square": chess.square_name(front),
        "rear_piece": chess.piece_name(rear_identity[0]),
        "rear_square": chess.square_name(rear),
        "net_material_gain_cp": replay.net_material_gain_cp,
        "replayed_uci": replay.replayed_uci,
    }


def _payoff_pin_confines_front(
    board_before: chess.Board,
    best: chess.Move,
    replay: Any,
    alignment: Dict[str, Any],
) -> Optional[dict]:
    """Payoff C: the pin confines the front piece, and it is deflected.

    Payoff A is the skewer story — create the line, then capture along
    it. A pin can pay off without the pinning piece ever capturing:
    when the rear piece is the king the pin is absolute, so the front
    piece's only legal moves lie on the pinning ray, and the single
    capture that ray allows is the pinning piece itself. Taking it is
    the only way out of the line, and it drags the front piece off
    whatever else it was doing.
    """
    if alignment["kind"] != "pin":
        return None
    board = board_before.copy(stack=False)
    initiator = board.turn
    attacker_square = alignment["attacker_square"]
    front = alignment["front_square"]
    rear = alignment["rear_square"]
    attacker_identity = None
    front_identity = None
    rear_identity = None
    deflected = False
    for index, uci in enumerate(replay.replayed_uci):
        move = chess.Move.from_uci(uci)
        mover = board.turn
        if index == 0:
            board.push(move)
            attacker = board.piece_at(attacker_square)
            front_piece = board.piece_at(front)
            rear_piece = board.piece_at(rear)
            if attacker is None or front_piece is None or rear_piece is None:
                return None
            if rear_piece.piece_type != chess.KING:
                return None
            if not board.is_pinned(front_piece.color, front):
                return None
            attacker_identity = (attacker.piece_type, attacker.color)
            front_identity = (front_piece.piece_type, front_piece.color)
            rear_identity = (rear_piece.piece_type, rear_piece.color)
            continue
        if not deflected:
            standing_attacker = board.piece_at(attacker_square)
            mover_piece = board.piece_at(move.from_square)
            if (
                mover != initiator
                and move.from_square == front
                and move.to_square == attacker_square
                and board.is_capture(move)
                and mover_piece is not None
                and (mover_piece.piece_type, mover_piece.color)
                == front_identity
                and standing_attacker is not None
                and (
                    standing_attacker.piece_type,
                    standing_attacker.color,
                ) == attacker_identity
                and board.is_pinned(mover_piece.color, front)
            ):
                deflected = True
                board.push(move)
                continue
            if move.from_square in (attacker_square, front, rear):
                return None
            if move.to_square in (attacker_square, front, rear):
                return None
        board.push(move)
    if not deflected:
        return None
    return {
        "kind": alignment["kind"],
        "creation_mode": (
            "direct"
            if alignment["attacker_square"] == best.to_square
            else "discovered"
        ),
        "attacker_piece": chess.piece_name(attacker_identity[0]),
        "attacker_square": chess.square_name(attacker_square),
        "front_piece": chess.piece_name(front_identity[0]),
        "front_square": chess.square_name(front),
        "rear_piece": chess.piece_name(rear_identity[0]),
        "rear_square": chess.square_name(rear),
        "net_material_gain_cp": replay.net_material_gain_cp,
        "replayed_uci": replay.replayed_uci,
    }


def _payoff_pin_blocks_defence(
    board_before: chess.Board,
    best: chess.Move,
    replay: Any,
    alignment: Dict[str, Any],
) -> Optional[dict]:
    """Payoff B: the pinned piece is not allowed to defend.

    Payoffs A and C both end with a capture on the pinning line. A pin
    can also pay off without anything on that line moving at all: the
    pin switches a defender off. The initiator lands on a square the
    pinned piece guards, and the recapture is illegal because taking
    would expose the king standing behind it.

    Legality itself is the proof. The recapture is pseudo-legal and not
    legal, which for a pinned piece can only mean the pin, and the
    landing square must have no other legal recapture at all, so the pin
    is the reason the move works rather than a shape that happens to be
    on the board.

    The shape is FjK5u (8/p4kpp/5p2/2Qb4/3P4/P3q2P/P5P1/1R5K b,
    Qxh3+ Kg1 Qxg2#): the bishop on d5 pins the g2 pawn to the king on
    h1, g2 is the only guard of h3, so gxh3 is illegal and mate follows.
    Pre-existing pins are claimed here too, as of 2026-09-22. They were
    excluded while the only caption available said the best move lined the
    pieces up -- false of a pin that predates the move. The caption now has
    an honest branch for creation_mode == "existing".
    """
    if alignment["kind"] != "pin":
        return None
    attacker_square = alignment["attacker_square"]
    front = alignment["front_square"]
    rear = alignment["rear_square"]
    board = board_before.copy(stack=False)
    initiator = board.turn
    attacker_identity = None
    front_identity = None
    for index, uci in enumerate(replay.replayed_uci):
        move = chess.Move.from_uci(uci)
        mover = board.turn
        board.push(move)
        if index == 0:
            attacker = board.piece_at(attacker_square)
            front_piece = board.piece_at(front)
            rear_piece = board.piece_at(rear)
            if attacker is None or front_piece is None or rear_piece is None:
                return None
            if rear_piece.piece_type != chess.KING:
                return None
            if board.king(front_piece.color) != rear:
                return None
            attacker_identity = (attacker.piece_type, attacker.color)
            front_identity = (front_piece.piece_type, front_piece.color)
        if mover != initiator:
            continue
        landing = move.to_square
        opponent = board.turn
        if board.king(opponent) != rear:
            continue
        standing_front = board.piece_at(front)
        standing_attacker = board.piece_at(attacker_square)
        if (
            standing_front is None
            or (standing_front.piece_type, standing_front.color)
            != front_identity
            or standing_attacker is None
            or (standing_attacker.piece_type, standing_attacker.color)
            != attacker_identity
        ):
            return None
        if front not in board.attackers(opponent, landing):
            continue
        if not board.is_pinned(opponent, front):
            continue
        if any(reply.to_square == landing for reply in board.legal_moves):
            continue
        recapture = chess.Move(front, landing)
        if (
            standing_front.piece_type == chess.PAWN
            and chess.square_rank(landing) in (0, 7)
        ):
            recapture = chess.Move(front, landing, promotion=chess.QUEEN)
        if not board.is_pseudo_legal(recapture):
            continue
        if board.is_legal(recapture):
            continue
        return {
            "kind": "pin",
            "creation_mode": (
                "direct"
                if attacker_square == best.to_square
                else "discovered"
            ),
            "attacker_piece": chess.piece_name(attacker_identity[0]),
            "attacker_square": chess.square_name(attacker_square),
            "front_piece": chess.piece_name(front_identity[0]),
            "front_square": chess.square_name(front),
            "rear_piece": chess.piece_name(chess.KING),
            "rear_square": chess.square_name(rear),
            "net_material_gain_cp": replay.net_material_gain_cp,
            "replayed_uci": replay.replayed_uci,
        }
    return None


def _stored_payoff(
    board_before: chess.Board,
    best: chess.Move,
    continuation: Sequence[Any],
    alignment: Dict[str, Any],
) -> Optional[dict]:
    """Replay the stored line once and try every payoff model on it."""
    replay = replay_stored_line(board_before, best, continuation)
    if not replay.complete:
        return None
    if not _consequence_is_proved(replay, board_before.turn):
        return None
    pre_existing = bool(alignment.get("alignment_pre_existing"))
    # Payoff A says "the attacker captured the target the alignment exposed".
    # When the move CREATED the alignment that is strong evidence, because the
    # move is what made the capture available. When the alignment was already
    # on the board it is close to no evidence at all: the capture may be
    # happening for reasons that have nothing to do with the line. Measured
    # over 1000 Lichess puzzles per theme, A supplied EVERY pre-existing
    # cross-fire -- 8 of 8 on mateIn2, 6 of 7 on backRankMate -- including a
    # king recapture (Kxf1) and a king retreat (Kh2) credited to a pin they
    # never touched. B and C do not have this failure: they prove the front
    # piece was confined or could not legally recapture, which is the pin
    # doing work. So A is kept for created alignments only.
    if pre_existing:
        # Only payoff C may admit an alignment that predates the move, because
        # only C proves the pin was LOAD-BEARING: it finds the recapture the
        # front piece would have to make and shows it is pseudo-legal but
        # illegal, i.e. the piece is genuinely stuck. A and B merely observe a
        # pin somewhere on the board while the move does its work elsewhere.
        #
        # Measured over 1000 Lichess puzzles per theme: C contributes 238 of
        # the 248 pre-existing pin fires with 3 cross-fires (all inspected,
        # all real pins Lichess simply headlined as mate themes). B adds 10
        # pin fires and BOTH bad hangingPiece fires -- 00hbV credits Nxe6 to
        # a pinned rook on d7 that never defended e6. Ten fires is not worth
        # a caption that says the pin did something it did not.
        payoff = _payoff_pin_blocks_defence(
            board_before, best, replay, alignment
        )
    else:
        payoff = (
            _payoff_uses_alignment(board_before, best, replay, alignment)
            or _payoff_pin_confines_front(board_before, best, replay, alignment)
            or _payoff_pin_blocks_defence(board_before, best, replay, alignment)
        )
    if payoff is not None and pre_existing:
        # Every payoff model derives creation_mode from where the attacker
        # stands, which cannot distinguish "I made this line" from "this line
        # was already here". The candidate knows, so say it -- the caption
        # then reads the truth instead of inferring it.
        payoff = dict(payoff)
        payoff["creation_mode"] = "existing"
    return payoff


def build_aligned_tactic_proof(
    board_before: chess.Board,
    played_move: str,
    best_move: str,
    pv_after_best: Sequence[Any],
    cp_loss: Any,
) -> Optional[AlignedTacticProofBundle]:
    try:
        played = parse_legal_move(board_before, played_move)
        best = parse_legal_move(board_before, best_move)
        loss = require_nonnegative_cp_loss(cp_loss)
    except (ValueError, TypeError):
        return None
    if played is None or best is None or played == best or loss < 100:
        return None

    candidate = _candidate_delta(board_before, best)
    if not candidate:
        return None
    kind = "pin" if candidate["front_value_vs_rear"] == "lower" else "skewer"
    concept_id = f"tactic.{kind}"

    before_independent = _ray_alignments(board_before, board_before.turn)
    after = board_before.copy(stack=False)
    after.push(best)
    after_independent = _ray_alignments(after, board_before.turn)
    key = (
        chess.parse_square(candidate["front_piece_square"]),
        chess.parse_square(candidate["rear_piece_square"]),
    )
    independent_alignment = after_independent.get(key)
    # The independent verifier still recomputes the ray from scratch on the
    # after-board and still makes the stored line prove the alignment paid
    # off. `key in before_independent` adds a third demand on top of those:
    # that the move INVENTED the line. That is a novelty test, not a
    # correctness test, and it is what actually refused pre-existing pins --
    # the candidate reached here and was dropped one line later. Novelty is
    # still required of a candidate that claims creation, because there the
    # detector and the verifier must agree about what changed.
    pre_existing = bool(candidate.get("alignment_pre_existing"))
    if (key in before_independent and not pre_existing) or (
        independent_alignment and independent_alignment["kind"] != kind
    ):
        independent_alignment = None
    # The same rule the classifier gate uses: a line the front piece can break
    # by taking the attacker is not a pin or skewer, whatever the stored line
    # later wins.
    if independent_alignment is not None and front_can_break_alignment(
        after,
        independent_alignment["attacker_square"],
        independent_alignment["front_square"],
    ):
        independent_alignment = None
    if independent_alignment is not None and pre_existing:
        # `independent_alignment` is rebuilt from the after-board, so it has
        # no idea the line predates the move -- and every payoff model infers
        # creation_mode from where the attacker STANDS, which reads an
        # unmoved attacker as "discovered". Without this the pre-existing
        # fires all render "<move> clears a line for your bishop", which is
        # the precise falsehood that kept them out. Copy, never mutate: the
        # dict is shared with `after_independent`.
        independent_alignment = dict(independent_alignment)
        independent_alignment["alignment_pre_existing"] = True
    payoff = (
        _stored_payoff(
            board_before, best, pv_after_best, independent_alignment
        )
        if independent_alignment
        else None
    )

    detector = DetectorProof(
        concept_id=concept_id,
        family="tactics",
        detector_id=f"shape:{kind}",
        detector_version=ALIGNED_PROOF_VERSION,
        calculation_id="canonical_aligned_before_after_delta",
        facts=(candidate,),
        acceptable_moves=(best.uci(),),
        counterfactual={
            "played_move": played.uci(),
            "best_move": best.uci(),
            "cp_loss": loss,
        },
    )
    verifier = VerifierProof(
        concept_id=concept_id,
        verifier_id="independent_ray_and_payoff_replay",
        verifier_version=ALIGNED_PROOF_VERSION,
        calculation_id="fresh_two_blocker_rays_plus_target_capture",
        verified=payoff is not None,
        acceptable_moves=(best.uci(),) if payoff else (),
        facts=(payoff,) if payoff else (),
    )
    return AlignedTacticProofBundle(detector=detector, verifier=verifier)
