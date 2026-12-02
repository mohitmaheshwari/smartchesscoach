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

from typing import Any, Dict, Optional, Tuple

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

# CG-13-17 only. The share of legal moves that may answer the threat and
# still leave the defence worth crediting. Locked from the 2026-12-02
# measurement in _defence_recognised's docstring: at 0.10 the row reads
# the solution move 3.7x more often than a random legal move, and every
# looser value collapses toward 1.0x. Raising it needs a new measurement,
# not an argument.
_CREDIT_MAX_HOLDING_FRACTION = 0.10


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


# Threat-local status, per §1 and §8 of the 2026-12-02 rulings. These
# describe what happened TO THE NAMED THREAT and say nothing about the
# move's global quality -- "defends T but hangs an unrelated piece" is a
# local success and a separate fault, and conflating them is what the
# split is for.
TR_NOT_APPLICABLE = "NOT_APPLICABLE"      # no threat was named
TR_UNAVOIDABLE = "UNAVOIDABLE"            # nothing answered it
TR_UNRESOLVED = "UNRESOLVED"              # answerability unknown
TR_NEUTRALIZES = "NEUTRALIZES"            # the move answered it
TR_COUNTERPLAY_PLAUSIBLE = "COUNTERPLAY_PLAUSIBLE"   # abstain on blame
TR_PERMITS_HARM = "PERMITS_HARM"          # ignored it, no counterplay


def _attributable_counter_threat(before: chess.Board, move: chess.Move
                                 ) -> Optional[Dict]:
    """A counter-threat this move actually did something for.

    REPLACES the novelty-plus-forcing-plus-75%-value gate, which the
    rulings reject outright: "A pre-existing counter-threat can be used
    soundly; a quiet move can create decisive timing; a pawn race is a
    legal alternating game tree, not a comparison of material prices."

    What survives from the old gate is ATTRIBUTION, and it has to,
    because of a measured failure. On
    k7/ppp5/8/3Q4/8/8/5PbP/R5K1 w the white queen on d5 hangs to the
    bishop on g2, and White also has a standing Qd8 mate that exists
    after literally any move. Counting that as counterplay made an
    irrelevant rook move read as a counter-attack and silenced a plainly
    neglected queen. A threat the move did nothing for is furniture.

    What is dropped is the VALUE COMPARISON. The old rule demanded the
    counter-threat be worth >=75% of the concession, which is a number I
    invented, and it is what produced the 11 promotion-race false
    accusations: counter-promoting is sound and often forced, and a pawn
    two squares out is not "forcing" by any test written here.
    """
    after = before.copy(stack=False)
    after.push(move)
    counter = describe_threat(after)
    if counter is None:
        return None

    standing = _opponent_already_faced(before)
    if standing is not None:
        same_kind = standing.get("threat_kind") == counter.get("threat_kind")
        same_square = (standing.get("threat_square")
                       == counter.get("threat_square"))
        if same_kind and same_square:
            new_cp = counter.get("threat_value_cp")
            old_cp = standing.get("threat_value_cp")
            if (isinstance(new_cp, (int, float))
                    and isinstance(old_cp, (int, float))):
                if new_cp <= old_cp:
                    return None          # furniture: the move added nothing
            else:
                return None              # furniture
    return counter


# The sound band the repo already uses for "another move was just as
# good" (services/detector_catalogue.py line 777). Reused rather than
# invented, so two rows cannot disagree about what sound means.
_SOUND_BAND_CP = 40.0


def _move_is_unsound(ctx: Any) -> Optional[bool]:
    """True / False / None, where None means UNSETTLED.

    None is the common answer and must stay distinguishable from False:
    "we could not tell" and "the move was fine" licence different
    things, and collapsing them is how an abstention becomes a clean
    bill of health.

    multipv entries are (score, move) pairs. Both orderings exist in
    this codebase -- detector_catalogue reads (sc, m) and
    predict_coach_move reads (s, cp) -- so the played move is matched
    defensively against either slot rather than by position.
    """
    rows = getattr(ctx, "multipv", None)
    if not rows:
        return None
    try:
        played = ctx.move.uci()
        played_san = None
        try:
            played_san = ctx.board.san(ctx.move)
        except Exception:
            pass

        scores = []
        mine = None
        for entry in rows:
            if not isinstance(entry, (tuple, list)) or len(entry) < 2:
                continue
            a, b = entry[0], entry[1]
            score = a if isinstance(a, (int, float)) else b
            token = b if isinstance(a, (int, float)) else a
            if not isinstance(score, (int, float)):
                continue
            scores.append(float(score))
            text = getattr(token, "uci", None)
            text = text() if callable(text) else str(token)
            if text == played or (played_san and text == played_san):
                mine = float(score)
        if not scores:
            return None
        if mine is None:
            # The played move was outside the searched set. That is not
            # evidence it was bad -- MultiPV is not exhaustive, which the
            # rulings state outright -- so it stays unsettled.
            return None
        return (max(scores) - mine) > _SOUND_BAND_CP
    except Exception:
        return None


def assess_threat_response(before: chess.Board, move: chess.Move
                           ) -> Tuple[str, Optional[Dict], Dict[str, Any]]:
    """Classify one move against the named threat. The shared witness.

    Returns (status, threat, detail). Both CG-05-02 and CG-13-17 read
    this and nothing else, so they cannot disagree about the same board.

    WHERE THE BURDEN SITS, and this is the substantive change. The old
    code accused unless counterplay was PROVEN sufficient. It now
    abstains whenever counterplay is PLAUSIBLE but unsettled, because
    settling it needs a candidate evaluation this context does not carry
    (no engine in the production deriver). The rulings are explicit:
    "If compensation remains plausible but unresolved, abstain on blame"
    and "For a coaching product, false accusations cost trust and cause
    wrong training."

    That trades recall for precision deliberately. A row that tells a
    900-rated child they ignored a threat when they were counter-
    promoting is worse than a row that says nothing.
    """
    detail: Dict[str, Any] = {}
    threat = describe_threat(before)
    if threat is None:
        return TR_NOT_APPLICABLE, None, detail

    legal = list(before.legal_moves)
    detail["legal_moves"] = len(legal)

    holding = _count_holding_moves(before, threat)
    if holding is None:
        detail["why"] = ("the holding-move scan refused this position, so "
                         "answerability is unknown")
        return TR_UNRESOLVED, threat, detail
    detail["answerable_by_legal_moves"] = holding
    if holding <= 0:
        return TR_UNAVOIDABLE, threat, detail

    if threat_is_answered(before, move, threat):
        # Local success. Says NOTHING about the move's global quality:
        # it may still hang something unrelated, which is a separate
        # fault recorded by a separate row.
        detail["all_legal_moves_answer"] = holding >= len(legal)
        return TR_NEUTRALIZES, threat, detail

    counter = _attributable_counter_threat(before, move)
    if counter is not None:
        detail["counter_threat"] = dict(counter)
        detail["why"] = ("a counter-threat attributable to this move "
                         "exists; whether it is sound needs a candidate "
                         "evaluation this context has no engine for")
        return TR_COUNTERPLAY_PLAUSIBLE, threat, detail

    return TR_PERMITS_HARM, threat, detail


def _sufficient_counter_threat(before: chess.Board, move: chess.Move,
                               neglected: Dict[str, Any]) -> Optional[Dict]:
    """DEPRECATED, kept only so an old caller fails loudly rather than
    silently reverting to the rejected 75% rule. Use
    assess_threat_response.
    """
    raise NotImplementedError(
        "the 75% compensation gate was rejected by the 2026-12-02 "
        "rulings and produced 11 false accusations in 400 on promotion "
        "races; call assess_threat_response instead")


def _unused_sufficient_counter_threat(before: chess.Board, move: chess.Move,
                                      neglected: Dict[str, Any]
                                      ) -> Optional[Dict]:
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
    status, threat, detail = assess_threat_response(ctx.board, ctx.move)

    # Accuse on ONE status only. Every other outcome -- unavoidable,
    # unresolved answerability, neutralised, or plausible counterplay --
    # is silence, which is the burden shift the rulings require.
    if status != TR_PERMITS_HARM:
        return None

    # AND the move must be shown UNSOUND before anybody is accused.
    #
    # MEASURED 2026-12-02, and this is why the row now needs an engine.
    # Reworking the counterplay clause fixed the 11 promotion races
    # (down to 2) but took the overall false-accusation rate on 400
    # verified defences from 2.75% to 5.75% -- a regression on the
    # headline metric, which the rulings warned against in the words
    # "do not optimize only to the 11 examples".
    #
    # I then checked all 23: ZERO were witness self-contradictions. In
    # every one the engine-verified solution DELIBERATELY gives up the
    # named material and does something better -- pushes a pawn to
    # promotion, takes the seventh rank. So the row was right that the
    # threat was ignored and wrong that ignoring it was a fault, and no
    # amount of threat-witness work fixes that: the compensation is
    # positional, so no threat witness can name it. The rulings say so
    # directly -- "A candidate preserving objective prospects without
    # identified compensation may still be sound; do not blame neglect."
    #
    # Hence `multipv`, which is in EXPENSIVE_NEEDS: this row is now
    # SKIPPED WITH A REASON in the nightly deriver, which carries no
    # engine, and runs only in the engine tier. A row that cannot tell
    # "ignored a threat" from "gave up material for something better"
    # must not accuse a 900-rated child, and going quiet is the correct
    # failure. Recall falls to zero in production until the engine tier
    # runs it; that is the price and it is the right way round.
    unsound = _move_is_unsound(ctx)
    if unsound is not True:
        return None

    return {
        "mechanism": "opponent_threat_neglect",
        "served_by": "services/detector_attention_rows.py",
        "threat_response": status,
        "threat": dict(threat or {}),
        "answerable_by_legal_moves": detail.get("answerable_by_legal_moves"),
        "played": ctx.move.uci(),
        "on_played_move": True,
        # The denominator this observation belongs to, carried with it so
        # no aggregation can quietly count it against all decisions.
        "eligible_denominator": "named_threat_with_at_least_one_answer",
        # Said out loud: this is an objective missed defence, not a
        # demonstrated behavioural lapse. The rulings separate
        # OBJECTIVELY_ANSWERABLE from AVOIDABLE_BEHAVIORAL_LAPSE, and
        # the second needs calibrated difficulty we do not have.
        "claim_tier": "objective_missed_defence",
        "not_claimed": ("that the defence was easy to find, or that he "
                        "was careless; both need calibrated difficulty"),
    }


def _defence_recognised(ctx: MoveContext) -> Optional[Dict[str, Any]]:
    """CG-13-17 Defensive move recognition.

    FIRE: a concrete threat existed and the move answers it.

    THE SCARCITY GATE IS GONE. I shipped `holding/legal < 0.10` earlier
    on 2026-12-02 and the rulings reject it in one line -- "scarcity
    measures combinatorics, not human difficulty" -- which is right, and
    explains why the gate silently turned a general defence row into a
    promotion-defence row: every position under that threshold was a
    pawn race, because a material threat is answered by many moves and
    a promotion by one or two.

    WHAT REPLACES IT IS NOT ANOTHER GATE. The rulings' instruction is
    that any sound defence is a FACTUAL application, and that the thing
    scarcity was groping at belongs in a separate field:

        If all legal moves answer T, factual success but no diagnostic
        contrast.

    So the row now fires on every answered threat and carries
    `diagnostic_contrast` beside the verdict. A position where 27 of 33
    moves hold is a real defence and a useless discriminator, and those
    are two different facts that an aggregator must be able to tell
    apart. Going silent threw the first one away.

    `p_def`, the share of legal moves that answer, is reported so a
    consumer can weight the evidence -- the rulings' human-relative
    credit needs a calibrated policy we do not have yet, and the move
    count is the honest placeholder with its own name, not a stand-in
    wearing difficulty's label.

    It also does NOT claim recognition. Playing a defence is applying
    one; whether he saw it is an assessment question, and the probe path
    answers that separately.
    """
    status, threat, detail = assess_threat_response(ctx.board, ctx.move)
    if status != TR_NEUTRALIZES:
        return None

    legal = detail.get("legal_moves") or 0
    holding = detail.get("answerable_by_legal_moves") or 0
    # "forced only legal move ... ineligible as mastery" -- with one
    # move there was no choice to get right.
    if legal <= 1:
        return None

    piece = ctx.board.piece_at(ctx.move.from_square)
    share = (float(holding) / legal) if legal else None
    return {
        "mechanism": "defensive_move_applied",
        "served_by": "services/detector_attention_rows.py",
        "threat_response": status,
        "threat": dict(threat or {}),
        "answerable_by_legal_moves": holding,
        "legal_moves": legal,
        # The share of legal moves that answer. NOT difficulty: it is a
        # combinatorial count, and naming it difficulty is the mistake
        # the rulings called out.
        "answering_move_share": round(share, 3) if share is not None else None,
        "diagnostic_contrast": bool(holding < legal),
        "defending_piece": (
            chess.piece_name(piece.piece_type) if piece else None),
        "is_capture": ctx.board.is_capture(ctx.move),
        "played": ctx.move.uci(),
        "on_played_move": True,
        "eligible_denominator": "named_threat_answerable_by_some_legal_move",
        "claim_tier": "factual_application",
        "not_claimed": ("that he recognised the threat, or that the "
                        "defence was hard to find; recognition needs a "
                        "direct task and difficulty needs calibration"),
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

    # Share the witness with CG-05-02 rather than re-deciding. The
    # deprecated 75% gate was still being called from here, and the
    # deliberate raise on it is what surfaced that -- two rows reading
    # one witness is the whole point of the split.
    status, _t, detail = assess_threat_response(before, ctx.move)
    if status != TR_PERMITS_HARM:
        return None
    holding = detail.get("answerable_by_legal_moves")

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
    # multipv is EXPENSIVE: this row is skipped with a reason in the
    # nightly deriver and runs in the engine tier. See the long note in
    # _threat_neglect -- without a candidate evaluation it cannot tell a
    # neglected threat from a deliberate material investment, measured
    # at 23 of 23 remaining false accusations.
    ("CG-05-02", "Opponent-threat neglect", "attention:threat_neglect",
     _threat_neglect, frozenset({"multipv"})),
    ("CG-05-10", "Last-move awareness", "attention:last_move_awareness",
     _last_move_awareness, frozenset({"prev_board"})),
    # Category 13, registered here rather than in a defence module so the
    # shared threat witness stays in one file. Two rows reading one
    # witness is the point; two witnesses would be the bug.
    ("CG-13-17", "Defensive move recognition", "defence:move_recognised",
     _defence_recognised, frozenset()),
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
