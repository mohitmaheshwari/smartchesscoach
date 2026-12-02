"""CG-05-02 and CG-05-10: did he answer the threat, and did he notice it arrive.

WHY THESE TWO, AND WHY NOW. They are the first vertical slice of the
Active Diagnostic programme. Both are GAME-mode rows: they read decisions
he has already played and need nothing from him, which is why they go
first -- an assessment-mode row cannot produce evidence until a human
sits down and answers something, and these can produce evidence tonight.

NOTHING HERE PROVES A THREAT FROM SCRATCH. `defensive_move_puzzle_proof`
already holds a threat witness that has been measured against an
independent label set: on 1,000 Lichess `defensiveMove` puzzles rated
600-1500 it named a threat on 61.9%, with 2.7% cross-fire on `fork` and
0.0% on `mateIn2` (recorded in that module, 2026-09-22). Writing a second
threat reader would have meant two sources of truth for one question and
a fresh unmeasured one at that. So these rows INVERT a verified prover:

    describe_threat(board)              -> the named threat, or None
    threat_is_answered(board, m, threat)-> did m deal with THAT threat
    _count_holding_moves(board, threat) -> how many legal moves do

THE COVERAGE CEILING IS INHERITED AND IS NOT HIDDEN. The witness names
four kinds of threat: in_check, mate_in_one, loses_material and
pawn_about_to_promote. A threat it cannot name is invisible to these
rows, so the denominator is explicitly "decisions where a threat was
named and at least one legal move answered it", never "all decisions".
61.9% on the one theme we can measure against is the floor it inherits;
a miss here is a silent no, which is why the payload always reports the
denominator it was counted against.

MUST-NOT-FIRE, CLAUSE BY CLAUSE. The catalogue's exclusions are each a
test, not a comment:

  "harmless attacks"        -> describe_threat's own _MIN_MATERIAL_THREAT_CP
                               floor; below it there is no named threat
  "unavoidable threats"     -> _count_holding_moves == 0, so nothing he
                               could have played would have answered it
  "threats first created
   after the move"          -> only the BEFORE board is ever read for the
                               threat; a threat the move creates cannot
                               enter
  "sound counterplay"       -> _sufficient_counter_threat below

THE COUNTERPLAY CLAUSE IS THE ONE THAT NEEDED NEW CODE, and it is the
one most likely to be wrong, so it is deliberately generous to him: a
counter-threat only has to be comparable, not larger. Giving the benefit
of the doubt costs recall and cannot manufacture a false accusation,
which is the right direction for a row that will eventually tell a
person they missed something.
"""

from typing import Any, Dict, Optional

import chess

from services.defensive_move_puzzle_proof import (_count_holding_moves,
                                                  describe_threat,
                                                  threat_is_answered)
from services.detector_bus import DetectorSpec, MoveContext, register

#: A counter-threat is sufficient if it is worth at least this fraction of
#: what was neglected. Below 1.0 on purpose: "sufficient counter-threat"
#: in the catalogue is a practical judgement, and a player who answers a
#: rook threat by threatening a rook-minus-a-bit has played a real
#: counter, not a blunder. Set where it cannot invent an accusation.
_COUNTER_PARITY = 0.75

#: Kinds that are their own answer. Handing the opponent a check or a
#: mate threat is counterplay whatever he neglected to defend.
_FORCING_KINDS = ("in_check", "mate_in_one")


def _opponent_already_faced(before: chess.Board) -> Optional[Dict]:
    """What the opponent was already up against before our move.

    A null move hands him the turn without changing a thing, so
    `describe_threat` then reports his side of the SAME position. This is
    the comparison that stops a standing threat being mistaken for
    counterplay -- see `_sufficient_counter_threat`.

    Returns None when the position cannot take a null move (we are in
    check), which is also the only case where it is not needed: a check
    is answered by any legal move, so the counterplay clause is never
    reached.
    """
    passed = before.copy(stack=False)
    try:
        passed.push(chess.Move.null())
    except (AssertionError, ValueError):
        return None
    return describe_threat(passed)


def _faced_by_player_in(prior: chess.Board):
    """What HE was facing in a position where the opponent is to move.

    Same null-move device as `_opponent_already_faced`, pointed the other
    way.

    Returns (determinable, threat). The flag matters: when the opponent
    was himself in check the position cannot take a null move, and then
    "what he was already facing" is UNANSWERABLE rather than "nothing".
    Collapsing those two would make the novelty test treat every such
    threat as brand new, which is the louder and wronger of the two
    possible mistakes.
    """
    passed = prior.copy(stack=False)
    try:
        passed.push(chess.Move.null())
    except (AssertionError, ValueError):
        return False, None
    return True, describe_threat(passed)


def _sufficient_counter_threat(before: chess.Board, move: chess.Move,
                               neglected: Dict[str, Any]) -> Optional[Dict]:
    """Did the move hand the opponent a comparable NEW problem of his own?

    After his move it is the opponent to play, so `describe_threat` on the
    resulting position describes what the OPPONENT now faces -- which is
    exactly the counter-threat. That sign is the whole trick and getting
    it backwards would turn every counter-attack into a neglect.

    NOVELTY IS REQUIRED, and leaving it out broke the row. Measured on
    k7/ppp5/8/3Q4/8/8/5PbP/R5K1 w, where White's queen on d5 hangs to the
    bishop on g2: White also has a standing Qd8 mate, which was there
    before the move and is still there after any move at all. Without a
    novelty test that mate counted as counterplay, so an irrelevant rook
    move read as a counter-attack and the row went quiet on a plainly
    neglected queen. A threat the player did not just create is not his
    counterplay; it is furniture.
    """
    after = before.copy(stack=False)
    after.push(move)
    counter = describe_threat(after)
    if counter is None:
        return None
    standing = _opponent_already_faced(before)
    if standing is not None:
        same_kind = standing.get("threat_kind") == counter.get("threat_kind")
        same_square = standing.get("threat_square") == counter.get("threat_square")
        if same_kind and same_square:
            new_cp = counter.get("threat_value_cp")
            old_cp = standing.get("threat_value_cp")
            if (isinstance(new_cp, (int, float))
                    and isinstance(old_cp, (int, float))):
                if new_cp <= old_cp:
                    return None          # furniture, not counterplay
            else:
                return None              # furniture, not counterplay
    kind = counter.get("threat_kind")
    if kind in _FORCING_KINDS:
        return counter
    if kind == "loses_material":
        mine = neglected.get("threat_value_cp")
        theirs = counter.get("threat_value_cp")
        if not isinstance(theirs, (int, float)):
            return None
        if not isinstance(mine, (int, float)):
            # The neglected threat has no cp figure (a check, a mate, a
            # promotion race). Material counterplay does not answer
            # those, so this is not counted as counterplay.
            return None
        if theirs >= mine * _COUNTER_PARITY:
            return counter
    if kind == "pawn_about_to_promote":
        # A promotion race the opponent now has to deal with is real
        # counterplay regardless of what was neglected.
        return counter
    return None


def _threat_neglect(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    """CG-05-02 Opponent-threat neglect.

    FIRE: a concrete opponent threat existed before the move, could
    reasonably be addressed, and the chosen move fails to address it or
    create sufficient counter-threat.
    """
    before = ctx.board
    threat = describe_threat(before)
    if threat is None:
        return None                      # nothing named: harmless or unseen

    holding = _count_holding_moves(before, threat)
    if holding is None:
        # The uniqueness scan refused this position (too many legal
        # moves). Answerability is then UNKNOWN, and an unknown
        # denominator must not become a fire: the "unavoidable threats"
        # exclusion would be untested.
        return None
    if holding <= 0:
        return None                      # unavoidable: he had no answer

    if threat_is_answered(before, ctx.move, threat):
        return None                      # he dealt with it

    counter = _sufficient_counter_threat(before, ctx.move, threat)
    if counter is not None:
        return None                      # sound counterplay

    return {
        "mechanism": "opponent_threat_neglect",
        "served_by": "services/detector_attention_rows.py",
        "threat": dict(threat),
        "answerable_by_legal_moves": holding,
        "played": ctx.move.uci(),
        "on_played_move": True,
        # The denominator this observation belongs to, carried with it so
        # no aggregation can quietly count it against all decisions.
        "eligible_denominator": "named_threat_with_at_least_one_answer",
    }


def _last_move_awareness(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    """CG-05-10 Last-move awareness.

    FIRE: fails to address a meaningful NEW threat created specifically
    by the opponent's immediately preceding move.

    MUST NOT FIRE on a threat already present and unchanged -- which is
    the entire reason this row needs `prev_board`. Without the position
    as it stood before the opponent moved, the novelty test has nothing
    to compare against and the row would silently become a duplicate of
    CG-05-02 on every old threat. That failure would not raise; it would
    just produce confident wrong fires, so the need is declared and the
    row is skipped where the caller cannot supply it.
    """
    before = ctx.board                   # after the opponent's move
    prior = ctx.prev_board               # before the opponent's move
    if prior is None:
        return None

    threat = describe_threat(before)
    if threat is None:
        return None

    # Was this same mechanism already there before the opponent moved?
    #
    # THE SIDE TO MOVE IN `prior` IS THE OPPONENT, NOT HIM. describe_threat
    # always reports what the side to move is facing, so calling it on
    # `prior` directly would compare HIS threats now against THEIRS then --
    # two different questions, and the novelty test would be noise. A null
    # move hands him the turn in that same position, which is what "what
    # he was already facing" means. This is the third sign error in one
    # family of rows today; the convention is always: describe_threat
    # answers for the side to move, so arrange the side to move first.
    determinable, old = _faced_by_player_in(prior)
    if not determinable:
        return None                      # cannot run the novelty test
    if old is not None:
        same_kind = old.get("threat_kind") == threat.get("threat_kind")
        same_square = old.get("threat_square") == threat.get("threat_square")
        if same_kind and same_square:
            new_cp = threat.get("threat_value_cp")
            old_cp = old.get("threat_value_cp")
            if (isinstance(new_cp, (int, float))
                    and isinstance(old_cp, (int, float))):
                if new_cp <= old_cp:
                    return None          # present and unchanged
            else:
                return None              # present and unchanged

    holding = _count_holding_moves(before, threat)
    if holding is None or holding <= 0:
        return None                      # unknown, or unavoidable

    if threat_is_answered(before, ctx.move, threat):
        return None

    counter = _sufficient_counter_threat(before, ctx.move, threat)
    if counter is not None:
        return None

    return {
        "mechanism": "last_move_awareness",
        "served_by": "services/detector_attention_rows.py",
        "threat": dict(threat),
        "threat_before_opponent_move": (dict(old) if old else None),
        "opponent_move": (ctx.prev_move.uci() if ctx.prev_move else None),
        "answerable_by_legal_moves": holding,
        "played": ctx.move.uci(),
        "on_played_move": True,
        "eligible_denominator": "new_named_threat_with_at_least_one_answer",
    }


ATTENTION_ROWS_REGISTERED = 0
for _did, _name, _qid, _fn, _needs in (
    ("CG-05-02", "Opponent-threat neglect", "attention:threat_neglect",
     _threat_neglect, frozenset()),
    ("CG-05-10", "Last-move awareness", "attention:last_move_awareness",
     _last_move_awareness, frozenset({"prev_board"})),
):
    try:
        register(DetectorSpec(detector_id=_did, name=_name, quality_id=_qid,
                              fn=_fn, needs=_needs))
        ATTENTION_ROWS_REGISTERED += 1
    except ValueError:
        # A duplicate id is the registry doing its job. Two algorithms
        # claiming one catalogue row means one is never heard from; the
        # answer is to measure both, never to register a second source
        # of truth.
        continue
