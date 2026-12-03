"""The item bank. First content: CG-15-12 Visualization, as ruled.

The 2026-12-03 ruling on CG-15-12 settled the construct and the modes:

  A. MENTAL BOARD UPDATING -- the start position stays visible, the
     moves are given, and the board does NOT update. This is the
     primary measurement, and it is the right one: over the board the
     position in front of you is always the start of the line you are
     calculating, and you hold the delta in your head. Handing the
     player the moves is deliberate -- choosing candidates belongs to
     calculation, not to visualization.
  B. HIDDEN BOARD -- shown, then hidden. Adds a memory load.
  C. BLINDFOLD -- notation only. Adds a notation-decoding load.

B and C keep their evidence separate, via the `mode` stratum, because
they measure A plus something else.

TWO VALIDITY GUARDS, both enforced here and both tested:

  1. THE ANSWER MUST NOT BE READABLE OFF THE VISIBLE START BOARD. In
     mode A the start position is in front of the player, so any task
     whose answer is the same before and after the sequence measures
     nothing. `_changed` rejects those.
  2. THE ANSWER MUST NOT BE READABLE OFF THE MOVE LIST. The ruling is
     explicit. So the presented notation has check and mate marks
     STRIPPED -- `Qh5+` would hand over a check-detection answer -- and
     a piece-location task never asks about the final move's own
     destination square, which the notation names.

Every answer is computed by replaying the line with python-chess, so
the reference answer is exact rather than engine-dependent.

Nothing here invents a position: lines come from the player's own
analysed games, from the stored `pv_after_best`. A position out of a
game he has already reviewed is marked `previously_reviewed`, which
demotes its evidence to diagnostic replay rather than quietly counting
as independent.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

import chess

from data.assessment_row_contracts import EvidenceMode
from services.micro_assessment import AssessmentItem, ItemForm

logger = logging.getLogger(__name__)

CG_VISUALIZATION = "CG-15-12"

#: Plies to ask the player to hold. Two is the floor at which any
#: updating is needed; beyond six this stops being visualization and
#: becomes memory.
MIN_PLIES = 2
MAX_PLIES = 6

PIECE_WORDS = {
    chess.PAWN: "pawn", chess.KNIGHT: "knight", chess.BISHOP: "bishop",
    chess.ROOK: "rook", chess.QUEEN: "queen", chess.KING: "king",
}

_LIMITATION = (
    "shows whether he can update a position in his head on this kind of "
    "line; it does not show what he calculates in a real game, and a "
    "player who sets the position up elsewhere cannot be detected"
)


class Task:
    PIECE_ON_SQUARE = "piece_on_square"
    MATERIAL_COUNT = "material_count"
    IN_CHECK = "in_check"
    SQUARE_DEFENDED = "square_defended"


def present_moves(board: chess.Board,
                  moves: Sequence[chess.Move]) -> List[str]:
    """SAN for display, with check and mate marks removed.

    `Qh5+` tells the player there is a check without any visualization,
    which the ruling forbids. Stripping the mark leaves the move
    unambiguous -- SAN identifies a move by piece, file and destination,
    never by the check suffix.
    """
    probe = board.copy(stack=False)
    out: List[str] = []
    for mv in moves:
        san = probe.san(mv)
        out.append(san.replace("+", "").replace("#", ""))
        probe.push(mv)
    return out


def _final_board(board: chess.Board,
                 moves: Sequence[chess.Move]) -> Optional[chess.Board]:
    probe = board.copy(stack=False)
    for mv in moves:
        if mv not in probe.legal_moves:
            return None
        probe.push(mv)
    return probe


def _changed_squares(start: chess.Board,
                     end: chess.Board) -> List[int]:
    """Squares whose occupant differs. Guard 1 lives here."""
    out = []
    for sq in chess.SQUARES:
        if start.piece_at(sq) != end.piece_at(sq):
            out.append(sq)
    return out


def _castling_squares(start: chess.Board,
                      moves: Sequence[chess.Move]) -> set:
    """Squares a castling move in the line vacated or filled.

    Asking what stands on f1 after `O-O` tests whether the player knows
    where the rook goes, which every player above beginner knows without
    picturing anything.
    """
    out: set = set()
    probe = start.copy(stack=False)
    for mv in moves:
        if probe.is_castling(mv):
            rank = 0 if probe.turn == chess.WHITE else 7
            # Every square castling can touch on that rank: the king's
            # origin and both destinations, and both rooks' origins and
            # destinations.
            out.update(chess.square(file_, rank)
                       for file_ in (0, 2, 3, 4, 5, 6, 7))
            out.add(mv.to_square)
        probe.push(mv)
    return out


def difficulty_features(start: chess.Board,
                        moves: Sequence[chess.Move]) -> Dict[str, int]:
    """Independent, counted features of the line. NOT a difficulty score.

    The ruling is explicit: store difficulty features independently and
    do not treat a hand-weighted complexity score as calibrated. An
    earlier version of this file collapsed captures and checks into a
    quiet/mixed/forcing bucket and used it as a stratum, which is
    exactly that mistake -- the weights were mine and nothing had
    validated them.

    So each feature is counted and stored on its own, for a calibration
    that has not happened yet. None of them is derived from whether the
    player answered correctly, which would be circular.
    """
    probe = start.copy(stack=False)
    moved_from: List[int] = []
    movers: List[int] = []
    captures = checks = 0
    before_attacked = {
        sq for sq in chess.SQUARES
        if probe.attackers(chess.WHITE, sq) or probe.attackers(chess.BLACK, sq)
    }
    for mv in moves:
        if probe.is_capture(mv):
            captures += 1
        piece = probe.piece_at(mv.from_square)
        if piece is not None:
            movers.append(mv.from_square)
        moved_from.append(mv.from_square)
        probe.push(mv)
        if probe.is_check():
            checks += 1
    after_attacked = {
        sq for sq in chess.SQUARES
        if probe.attackers(chess.WHITE, sq) or probe.attackers(chess.BLACK, sq)
    }

    # "Repeated piece movement" -- the same square moved from twice
    # cannot happen, so this tracks a piece that moved more than once by
    # following destinations back into later origins.
    repeated = 0
    seen_dest: Dict[int, int] = {}
    probe2 = start.copy(stack=False)
    for mv in moves:
        if mv.from_square in seen_dest:
            repeated += 1
        seen_dest[mv.to_square] = seen_dest.pop(mv.from_square, 0) + 1
        probe2.push(mv)

    return {
        "sequence_length": len(moves),
        "distinct_moved_squares": len(set(moved_from)),
        "capture_transformations": captures,
        "checks_in_line": checks,
        "repeated_piece_moves": repeated,
        "squares_attack_gained": len(after_attacked - before_attacked),
        "squares_attack_lost": len(before_attacked - after_attacked),
        "pieces_on_board_at_start": chess.popcount(start.occupied),
        "legal_moves_at_end": probe.legal_moves.count(),
    }


def build_visualization_item(
        fen: str, moves: Sequence[Any], *, item_id: str,
        mode: str = EvidenceMode.INDEPENDENT,
        task: Optional[str] = None,
        previously_reviewed: bool = False,
        source: str = "own_game",
        source_game_id: Optional[str] = None) -> Optional[AssessmentItem]:
    """One verified CG-15-12 item, or None when no valid task exists.

    Returning None is the normal case for many lines: a quiet sequence
    that changes nothing interesting cannot carry a visualization task,
    and inventing one would produce an item that measures reading.
    """
    from services.stored_line_verifier import parse_legal_move
    try:
        start = chess.Board(fen)
    except Exception:                                          # noqa: BLE001
        return None

    parsed: List[chess.Move] = []
    probe = start.copy(stack=False)
    for raw in moves:
        mv = parse_legal_move(probe, raw)
        if mv is None:
            break
        parsed.append(mv)
        probe.push(mv)
    if not (MIN_PLIES <= len(parsed) <= MAX_PLIES):
        return None

    end = _final_board(start, parsed)
    if end is None:
        return None
    changed = _changed_squares(start, end)
    if not changed:
        return None                    # nothing to visualize

    shown = present_moves(start, parsed)
    last_dest = parsed[-1].to_square
    depth = len(parsed)
    # The denominator strata are FACTUAL only: the representation mode
    # and the sequence length. Everything else about difficulty is
    # stored as an independent counted feature, because weighting those
    # into a single stratum would be an uncalibrated judgement.
    feats = difficulty_features(start, parsed)
    strata = tuple(sorted(
        [("mode", mode), ("plies", str(depth)), ("task", task or "auto")]
        + [("feature_%s" % k, str(v)) for k, v in feats.items()]))

    common = dict(
        canonical_ids=(CG_VISUALIZATION,),
        fen=fen,
        verified_by="python-chess replay of the given legal sequence; the "
                    "answer is the exact resulting position, not an engine "
                    "opinion",
        limitations=_LIMITATION,
        source=source, source_game_id=source_game_id,
        mode=mode, previously_reviewed=previously_reviewed,
        captures_confidence=True,
        strata=strata,
    )

    order = ([task] if task else
             [Task.PIECE_ON_SQUARE, Task.MATERIAL_COUNT, Task.IN_CHECK,
              Task.SQUARE_DEFENDED])
    for want in order:
        built = _build_task(want, start, end, parsed, shown, changed,
                            last_dest, item_id, depth, common)
        if built is not None:
            return built
    return None


def _line_text(shown: Sequence[str]) -> str:
    return " ".join(shown)


def _build_task(task, start, end, parsed, shown, changed, last_dest,
                item_id, depth, common) -> Optional[AssessmentItem]:
    line = _line_text(shown)

    if task == Task.PIECE_ON_SQUARE:
        # Guard 1: the square's occupant must have CHANGED, or the
        # visible start board answers it.
        # Guard 2: never the final move's destination, which the
        # notation names outright.
        # An occupied square is the better question, but a square the
        # sequence EMPTIED is also a visualization fact and widens
        # coverage a lot: short capture chains change almost nothing
        # except the last destination, and without this the generator
        # produced no piece-location item at all on real games.
        # GUARD 2 again, a case found on real games: after `O-O`, asking
        # what stands on f1 is a question about the castling RULE, not
        # about visualizing anything. Twenty of ninety-one generated
        # items answered "white rook" and many were exactly this. So
        # squares that a castling move in the line moved a king or rook
        # to or from are excluded.
        castle_squares = _castling_squares(start, parsed)
        occupied = [sq for sq in changed
                    if sq != last_dest and sq not in castle_squares
                    and end.piece_at(sq) is not None]
        emptied = [sq for sq in changed
                   if sq != last_dest and sq not in castle_squares
                   and end.piece_at(sq) is None
                   and start.piece_at(sq) is not None]
        options = occupied or emptied
        if not options:
            return None
        sq = sorted(options)[0]
        piece = end.piece_at(sq)
        answer = ("empty" if piece is None else
                  "%s %s" % ("white" if piece.color else "black",
                             PIECE_WORDS[piece.piece_type]))
        return AssessmentItem(
            item_id="%s:piece" % item_id,
            purpose="can he update the position in his head and say what "
                    "ends up on a square the sequence changed",
            form=ItemForm.CHOICE,
            answers=(answer,),
            denominator_unit="one first-attempt visualization task on a "
                             "verified legal sequence, stratified by "
                             "representation mode and sequence length",
            prompt="From the position shown, play these moves in your head "
                   "without moving the pieces: %s. What is then standing on "
                   "%s?" % (line, chess.square_name(sq)),
            hints=("Follow the sequence one move at a time and keep track "
                   "of that one square.",),
            feedback_correct="Correct - you tracked the sequence.",
            feedback_wrong="Not that one. Replay the moves one at a time "
                           "and watch that square.",
            **common)

    if task == Task.MATERIAL_COUNT:
        # GUARD 2, the hard case. A TOTAL piece count is invalid: the
        # move list already says how many captures happened -- count the
        # `x` characters -- so "how many pieces are left" is arithmetic
        # on the notation and needs no visualization at all. The first
        # version of this generator asked exactly that, and every item
        # it produced from real games was answerable without a board.
        #
        # A count of ONE colour's ONE piece type is different: `Bxe6`
        # does not say WHAT stood on e6, so the player must hold the
        # position to know whether a pawn or a bishop came off.
        changed_kinds: List[Tuple[bool, int, int]] = []
        for colour in (chess.WHITE, chess.BLACK):
            for kind in (chess.PAWN, chess.KNIGHT, chess.BISHOP,
                         chess.ROOK, chess.QUEEN):
                was = len(start.pieces(kind, colour))
                now = len(end.pieces(kind, colour))
                if was != now:
                    changed_kinds.append((colour, kind, now))
        if not changed_kinds:
            return None
        colour, kind, now = changed_kinds[0]
        who = "White" if colour else "Black"
        noun = PIECE_WORDS[kind] + ("s" if now != 1 else "")
        return AssessmentItem(
            item_id="%s:material" % item_id,
            purpose="can he track WHAT comes off through a sequence he "
                    "holds in his head, which the notation does not say",
            form=ItemForm.CHOICE,
            answers=(str(now),),
            denominator_unit="one first-attempt visualization task on a "
                             "verified legal sequence, stratified by "
                             "representation mode and sequence length",
            prompt="From the position shown, play these moves in your head: "
                   "%s. How many %s does %s then have?"
                   % (line, noun, who),
            hints=("The move list says a capture happened; it does not say "
                   "what was taken. Picture the square.",),
            feedback_correct="Correct.",
            feedback_wrong="Not quite - picture what was standing on the "
                           "captured square.",
            **common)

    if task == Task.IN_CHECK:
        # Guard 2 is handled by present_moves(), which strips +/#. A
        # non-checking line would make this a free "no", so only build
        # it when the answer is yes.
        if not end.is_check():
            return None
        return AssessmentItem(
            item_id="%s:check" % item_id,
            purpose="can he see that the resulting position is a check "
                    "without the notation telling him",
            form=ItemForm.CHOICE,
            answers=("yes",),
            denominator_unit="one first-attempt visualization task on a "
                             "verified legal sequence, stratified by "
                             "representation mode and sequence length",
            prompt="From the position shown, play these moves in your head: "
                   "%s. Is the side to move then in check?" % line,
            hints=("Look at where the king stands at the end of the line.",),
            feedback_correct="Correct - it is a check.",
            feedback_wrong="It is a check. Trace the lines to the king.",
            **common)

    if task == Task.SQUARE_DEFENDED:
        options = [sq for sq in changed if sq != last_dest]
        if not options:
            return None
        sq = sorted(options)[0]
        side = end.turn
        defended = bool(end.attackers(not side, sq))
        return AssessmentItem(
            item_id="%s:defended" % item_id,
            purpose="can he see the attack and defence relations of the "
                    "position he has built in his head",
            form=ItemForm.CHOICE,
            answers=("yes" if defended else "no",),
            denominator_unit="one first-attempt visualization task on a "
                             "verified legal sequence, stratified by "
                             "representation mode and sequence length",
            prompt="From the position shown, play these moves in your head: "
                   "%s. Is %s then guarded by %s?"
                   % (line, chess.square_name(sq),
                      "White" if not side else "Black"),
            hints=("Count the defenders of that square at the end of the "
                   "line.",),
            feedback_correct="Correct.",
            feedback_wrong="Not quite - count the defenders at the end of "
                           "the line.",
            **common)
    return None


# ---------------------------------------------------------------------
# From the player's own games
# ---------------------------------------------------------------------
#: No single answer may take more than this share of the bank. A bank
#: where one answer dominates is defeated by always giving that answer,
#: and the first real-game run of this generator produced a bank whose
#: every piece-location answer was "empty" -- short capture chains
#: vacate more squares than they fill, so the degeneracy is structural
#: rather than bad luck. Guessing resistance is a validity property, so
#: it is enforced here and not left to whoever builds the bank.
MAX_SHARE_OF_ONE_ANSWER = 0.34


def balance_bank(items: Sequence[AssessmentItem], *,
                 max_share: float = MAX_SHARE_OF_ONE_ANSWER
                 ) -> List[AssessmentItem]:
    """Drop items until no single answer dominates the bank.

    Order is preserved, so the uncertainty ranking still decides what is
    asked first; this only removes the surplus copies of one answer.
    """
    kept: List[AssessmentItem] = []
    counts: Dict[str, int] = {}
    for it in items:
        key = str(it.answers[0]) if it.answers else ""
        allowed = max(1, int(max_share * max(len(kept) + 1, 3)))
        if counts.get(key, 0) >= allowed:
            continue
        kept.append(it)
        counts[key] = counts.get(key, 0) + 1
    return kept


#: Skip the opening: book moves are recalled, not visualized.
FIRST_PLY = 8
#: Plies between sampled positions, so one game does not supply a dozen
#: near-identical items.
PLY_STRIDE = 3


async def candidates_for(db: Any, user_id: str, *,
                         limit_games: int = 25,
                         max_items: int = 12) -> List[AssessmentItem]:
    """Build visualization items from the player's own PLAYED games.

    Why the PGN and not the stored engine lines, measured 2026-12-03 on
    one real player:

      * `pv_after_best` gave **8 items from 40 games**, and the answer
        was "empty" on **8 of 8** -- so always answering "empty" scored
        100 per cent and `balance_bank` correctly cut the servable bank
        to one item. Engine PVs are stored at critical moves and are
        dominated by capture exchanges, which vacate squares rather than
        filling them.
      * the played continuation out of the PGN gave **91 items from 25
        games, 13 distinct answers, the most common at 22 per cent** --
        inside the guessing cap.

    Consecutive `move_evaluations` are NOT a legal sequence, which is
    the other reason this reads the PGN: for the game checked, every
    entry was the user's own move and the opponent's replies were
    absent, so pushing them in order is illegal by the second ply.
    """
    if db is None:
        return []
    import io as _io

    import chess.pgn

    try:
        games = await db.games.find(
            {"user_id": user_id, "pgn": {"$ne": None}},
            {"_id": 0, "game_id": 1, "pgn": 1, "reviewed": 1}
        ).limit(limit_games).to_list(length=limit_games)
    except Exception:                                          # noqa: BLE001
        logger.warning("[assessment items] could not read games",
                       exc_info=True)
        return []

    built: List[AssessmentItem] = []
    for row in games:
        gid = row.get("game_id")
        try:
            game = chess.pgn.read_game(_io.StringIO(row.get("pgn") or ""))
            if game is None:
                continue
            moves = list(game.mainline_moves())
        except Exception:                                      # noqa: BLE001
            continue
        if len(moves) < FIRST_PLY + MAX_PLIES:
            continue
        board = game.board()
        positions = [board.fen()]
        for mv in moves:
            board.push(mv)
            positions.append(board.fen())

        for start in range(FIRST_PLY, len(moves) - MAX_PLIES, PLY_STRIDE):
            # A surplus, because balance_bank drops some and a bank
            # trimmed to exactly max_items would end up unbalanced.
            if len(built) >= max_items * 6:
                break
            seq = [m.uci() for m in moves[start:start + 4]]
            if len(seq) < MIN_PLIES:
                break
            item = build_visualization_item(
                positions[start], seq,
                item_id="vis:%s:%d" % (gid, start),
                mode=EvidenceMode.INDEPENDENT,
                previously_reviewed=bool(row.get("reviewed")),
                source="own_game", source_game_id=gid)
            if item is not None:
                built.append(item)

    # Reject on DEMONSTRATED shortcut first: an item a notation-only,
    # final-move-only, unchanged-start-board, castling-rule, wording or
    # prior-exposure actor can answer did not need visualizing. Measured
    # on 379 items from 25 real games, those six actors beat none of
    # them, which is what the three hand-fixes were for.
    from services.visualization_shortcut_actors import (
        bank_health, reject_shortcuttable,
    )
    sound, beaten = reject_shortcuttable(built)
    if beaten:
        logger.info("[assessment items] rejected by shortcut actor: %s",
                    beaten)

    # Only THEN flatten, and only if a constant guesser would do well.
    # Trimming the surplus of one answer is not the same as deleting
    # every item whose answer happens to be popular.
    informative = [it for it in sound
                   if it.answers and str(it.answers[0]) != "empty"]
    rest = [it for it in sound if str(it.answers[0]) == "empty"]
    ordered = informative + rest
    if bank_health(ordered).guessable:
        ordered = balance_bank(ordered)
    return ordered[:max_items]


# ---------------------------------------------------------------------
# Outcomes: the taxonomy from the 2026-12-03 ruling
# ---------------------------------------------------------------------
class VisOutcome:
    """Why this attempt counts, or why it does not.

    Richer than correct/incorrect on purpose. A player who typed a
    square when asked for a piece has not failed to visualize, and a
    player shown the answer first has not succeeded at it. Collapsing
    those into a pass rate is how an assessment ends up measuring its
    own delivery.
    """

    INVALID_ITEM = "INVALID_ITEM"
    MISSING_DATA = "MISSING_DATA"
    CONTAMINATED = "CONTAMINATED"
    ASSISTED = "ASSISTED"
    FAMILIAR_ITEM = "FAMILIAR_ITEM"
    ABSTAIN = "ABSTAIN"
    SUCCESS = "SUCCESS"
    FAILURE = "FAILURE"


#: Outcomes that are evidence ABOUT VISUALIZATION. The rest are kept as
#: separate learning evidence, per the ruling, and never pooled in.
SCORING_OUTCOMES = frozenset({VisOutcome.SUCCESS, VisOutcome.FAILURE})


def _answer_space(item: AssessmentItem) -> List[str]:
    """What a comprehending answer looks like for this item.

    Used to tell a misunderstanding from a wrong reconstruction. The
    ruling asks for `task_comprehension_established`; asking the player
    whether he understood would be self-report and would cost a tap, so
    it is derived from whether the answer is even in the right space.
    """
    prompt = (item.prompt or "").lower()
    if "how many" in prompt:
        return [str(n) for n in range(0, 33)]
    if "is the side to move then in check" in prompt or "guarded by" in prompt:
        return ["yes", "no"]
    out = ["empty"]
    for colour in ("white", "black"):
        for word in PIECE_WORDS.values():
            out.append("%s %s" % (colour, word))
    return out


def evaluate_visualization(item: AssessmentItem,
                           attempt: Dict[str, Any]) -> str:
    """Classify one attempt. Mirrors the ruling's own ordering.

    `attempt` carries: answer, submitted, revealed, assisted,
    prior_exposure. The order matters -- contamination is checked before
    correctness, so a revealed answer can never be read as a success.
    """
    from services.micro_assessment import grade, validate_item
    from services.visualization_shortcut_actors import (
        validate_item as shortcut_beats,
    )

    if validate_item(item):
        return VisOutcome.INVALID_ITEM
    if shortcut_beats(item):
        # An item a shortcut actor beats is not a visualization item,
        # whatever the player did with it.
        return VisOutcome.INVALID_ITEM
    if not attempt.get("submitted"):
        return VisOutcome.MISSING_DATA
    if attempt.get("revealed") or attempt.get("final_position_revealed"):
        return VisOutcome.CONTAMINATED
    if attempt.get("assisted") or int(attempt.get("hint_level") or 0) > 0:
        return VisOutcome.ASSISTED
    if (attempt.get("prior_exposure") or item.prior_exposure
            or item.solution_seen_before or item.previously_reviewed):
        return VisOutcome.FAMILIAR_ITEM

    answer = attempt.get("answer")
    space = [s.lower() for s in _answer_space(item)]
    given = " ".join(str(answer or "").strip().lower().split())
    if not given:
        return VisOutcome.MISSING_DATA
    if given not in space:
        # Not a wrong reconstruction: the response is not even the kind
        # of thing the question asked for.
        return VisOutcome.ABSTAIN

    key = ("choice" if item.form == ItemForm.CHOICE else
           "line" if item.form == ItemForm.LINE else "move")
    return (VisOutcome.SUCCESS if grade(item, {key: answer})
            else VisOutcome.FAILURE)
