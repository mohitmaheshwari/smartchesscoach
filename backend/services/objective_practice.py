"""The map from a coaching objective to a situation the student can play.

docs/objective_practice_connection_scope.md. Directive section 6.

Before this module the two halves existed and never met. The objective side is
real: `user_active_focus` holds one active weakness focus for 60 users
(measured in prod 2026-12-08), carrying the evidence it was picked on and the
one-line instruction the student was given. The situation side is real too:
`move_observations` holds 822,945 rows, each one a decision the student
actually made, with the position in front of them at the time. And Play With
Coach has taken a `starting_fen` since it was written.

Nothing joined them. 0 of 516 coach sessions ever started from a position
other than the opening, so the "Today's goal" card was a sentence next to a
board that knew nothing about it.

What this module does NOT do, per the directive's boundaries: it adds no
detector, no prover and no lesson type, it does not touch the teaching engine,
and it never writes to the focus. It reads rows that already exist and names
one of them.

Two objectives, not one, because a map with a single entry is not a map. They
are the two stored topic_keys with a board source a detector can prove:

    piece_safety    36 of 60 users   36/36 have >=5 positions (median 43, min 7)
    missed_tactic    7 of 60 users    7/7 have >=1, 6/7 have >=5 (median 12)

The other two stored objectives got nothing, and that was reported rather than
papered over:

    king_safety     6 users   0 of 6 have a position any detector proves
    time_management 11 users  not a board objective at all

So 43 of 60 users (72%) could be handed practice and 17 could not.

THE THIRD OBJECTIVE, 2026-12-09: `opponent_threats`, and what king_safety now
maps to.
--------------------------------------------------------------------------
A student whose objective is king_safety was handed a coaching objective with
no practice at all. The fix is NOT a king-safety detector. It is the one live
primitive that records the student failing to answer something concrete:

    ignored_opponent_threat   boolean on move_observations. Set in
      services/move_observation_deriver.py:1206 as "the opponent's previous
      move created a threat AND this move was not good enough"
      (`_is_good_enough`: evaluation in best/excellent/good/brilliant and
      cp_loss < 50). It already feeds `axis:threat_answered` with calibrated
      peer rates (services/player_behaviour_reading.py).

    Field coverage reported by the owner on 2026-12-09 -- 827,245 of 827,259
    rows carry the field -- is HIS measurement, not re-measured here. Nothing
    in this module depends on the number.

Deliberately NOT built on `ignored_king_attack`
(services/cognitive_gap_subtypes.py:202), which fires on "three or more
squares in the king ring are attacked" plus a quiet move plus cp_loss. That
counts attackers; it does not establish that anything is threatened, and
counting-based king-safety teaching was rejected by review. So this objective
is named after threats, says "threat" to the student, and never says
"pieces near your king".

king_safety is therefore an ALIAS (`OBJECTIVE_ALIASES`) rather than a third
spelling of the same thing: the stored focus still reads king_safety, the
practice it resolves to is the one there is evidence for, and the student is
told about threats because that is what is actually being graded.

One position does not become a lesson just because a detector named it. The
chain a missed_tactic position has to clear before a student sees it, in order
and each with its own job:

    the detector nominates     `tactic_opportunity`, already stored
    a board prover rejects     `_moves_that_actually_win`: no engine, drops a
      what provably loses      nomination that loses material outright
    the stored engine verdict  `comparative_claim_holds`: the move actually
      supports the comparison  played has to reach the error label
    the engine endorses the    `endorse_target`: the move the student will be
      move as worth finding    asked for has to be one the engine would ask
                               for in that position
    the recall sentence is     `caption_pipeline.build_practice_recall`
      board-verified

Added 2026-12-09, reviewer: dropping a false sentence about a nominated move
left the inferior move itself still being taught. A nomination is a
nomination; the engine is what says whether finding it is worth a student's
time. Where it cannot say, nothing is served.
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

SCHEMA_VERSION = "objective_practice.v1"

# How many recent qualifying positions to pull before filtering out the ones
# already served. The store it filters against holds 118 rows in total, so a
# student cannot have exhausted a window this size.
CANDIDATE_LIMIT = 40

# Assistance levels recorded with an attempt (directive section 9 asks for
# "assistance provided"). Kept to two: either the student was shown the extra
# line or they were not.
ASSIST_NONE = "none"
ASSIST_HINT = "hint_shown"


# ---------------------------------------------------------------------------
# objective definitions
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class PracticeObjective:
    """One objective, and how to turn it into a position and a verdict."""

    topic_key: str
    # The question the student is asked to hold in their head. Two sentences
    # at most, plain English, no numbers.
    question: str
    # The mongo predicate that finds a decision this objective is about. It is
    # the detector's own verdict, never a cp_loss ranking: ranking by raw
    # cp_loss picks positions that were already lost.
    selector: Mapping[str, Any]
    # Reads the chosen observation row and returns the one or more moves that
    # satisfy the objective, or None when the row does not name any.
    target_moves: Callable[[Mapping[str, Any]], Optional[List[str]]]
    # No `recall` field: the "which moment is this" sentence is built and
    # board-verified in the central caption layer, by objective key.


def _ds_targets(row: Mapping[str, Any]) -> Optional[List[str]]:
    """piece_safety is graded by the prover, not by a stored move list.

    `destination_safety_exact` proves that the square the student moved TO
    could be taken. It does not name a safe alternative, and inventing one
    would be a claim nothing here can support. The grader runs the same
    prover on whatever the student plays instead.
    """
    return None


def _threat_targets(row: Mapping[str, Any]) -> Optional[List[str]]:
    """opponent_threats names NO correct move, for the same reason piece_safety does not.

    The stored field proves the student's reply did not hold. It does not
    name a reply that would have, and there is rarely one: a threat can be
    answered by moving the piece, by guarding it, by taking the attacker, by
    blocking, or by a counter-threat. Nominating one of those as "the answer"
    would be a claim this module cannot support, so the grader runs an
    existing threat prover on whatever the student plays instead.
    """
    return None


# Which named threats are served as practice. `describe_threat` names four
# kinds; one of them is excluded, and not as a quality filter:
#
#   in_check   `threat_is_answered` answers this kind from LEGALITY alone --
#              getting out of check is what makes a move legal -- so every
#              legal move except one that walks into mate would be graded
#              "met". The grader could not tell answering the threat from
#              playing any move at all, so the position is not served. Not a
#              threshold and not a judgement about checks; it is the one kind
#              this grader cannot distinguish.
#
# The three that are served are the ones where answering is a real decision:
# the opponent's mate in one, material that can be taken on a named square
# (floor: one pawn, `_MIN_MATERIAL_THREAT_CP`), and a pawn about to queen.
SERVED_THREAT_KINDS = ("mate_in_one", "loses_material", "pawn_about_to_promote")


def _nameable_threat(fen: Optional[str]) -> Optional[Dict[str, Any]]:
    """The threat the side to move is facing, if an existing prover can name it.

    No new prover: this is `services/defensive_move_puzzle_proof.describe_threat`,
    the board-only (no engine) threat namer already shipped for the
    `defensiveMove` work, paired here with that module's own
    `threat_is_answered`.

    The one measurement quoted from it is the one it re-measured on
    2026-12-02 and stands behind: on 1,000 Lichess `defensiveMove` puzzles
    rated 600-1500 it names a threat at all in 61.9% of positions. Its older
    cross-fire figures (2.7% on `fork`, 0.0% on `mateIn2`) are NOT quoted
    here: that module records them as predating its 2026-12-02 null-move fix
    and says they are not to be used as a baseline. So how often this namer
    is wrong about a threat is not established, and nothing here claims it.

    Returns None when the position does not parse, when no threat can be
    named, or when the only threat is one this grader cannot distinguish from
    legality (see SERVED_THREAT_KINDS). A position that cannot be graded is
    not served.
    """
    if not fen:
        return None
    import chess

    from services.defensive_move_puzzle_proof import describe_threat

    try:
        board = chess.Board(str(fen))
    except ValueError:
        return None
    try:
        threat = describe_threat(board)
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("objective_practice: threat namer failed (%s)",
                       str(exc)[:120])
        return None
    if not threat or threat.get("threat_kind") not in SERVED_THREAT_KINDS:
        return None
    return dict(threat)


def _recall(objective_key: str, row: Mapping[str, Any]) -> Dict[str, Any]:
    """The "which moment is this" sentence, built and verified elsewhere.

    No chess prose is assembled in this module. The sentence is chess
    teaching about a real position, so it belongs in the central caption
    layer and goes through the same board verifier as every other caption
    (services/caption_pipeline.build_practice_recall). An unverifiable
    sentence comes back neutral rather than shipped.
    """
    from services.caption_pipeline import build_practice_recall
    return build_practice_recall(objective_key, row)


def _tactic_targets(row: Mapping[str, Any]) -> Optional[List[str]]:
    """The moves the opportunity detector can actually prove win something.

    Only the `coachable` branches are read. On the raw `fires` flag a sampled
    row called Bxe2 a missed chance when the player had taken the same queen
    with a different piece, and the detector itself said coachable: false.
    `fires` is 20,410 rows in the corpus; `coachable` is 4,891.
    """
    opp = row.get("tactic_opportunity") or {}
    moves: List[str] = []
    for branch in ("mate_in_one", "free_material"):
        part = opp.get(branch) or {}
        if part.get("coachable") is True:
            for uci in part.get("chances") or []:
                if isinstance(uci, str) and uci and uci not in moves:
                    moves.append(uci)
    # NOT payoff-gated here. `student_went_for_the_same_target` reads this to
    # compare destination SQUARES -- a relevance check, not a claim about
    # winning anything -- and gating it there made that safeguard silently
    # weaker (it broke two of its own tests, which is how this was caught).
    # The payoff gate belongs where the nomination is served to the student as
    # a move to find: see `_moves_that_actually_win` in
    # `select_practice_situation`.
    return moves or None


def _moves_that_actually_win(fen: Optional[str],
                             moves: Sequence[str]) -> List[str]:
    """Keep only the nominations that pay off against the opponent's best reply.

    The detector's `chances` list establishes that nothing recaptures on the
    square. That is not the same claim as "this wins material", and on
    2026-12-09 the difference reached a student as a false sentence. The same
    list feeds this surface, so the same correction belongs here.

    `forced_material_gain` is the existing payoff prover (services/
    tactic_payoff.py) -- exhaustive over every opponent reply plus the mover's
    best follow-up capture, board only, no engine. It is what the drill serve
    gate already runs on, and it was simply never applied at this selection
    point.

    Measured honestly on
    `r1bqkb1r/pppp1ppp/2n5/4p1N1/2B1n3/8/PPPP1PPP/RNBQK2R w KQkq - 0 5`:
    this prover scores the bad nomination Nxe4 at **+300** and does NOT reject
    it, because the refutation (d5, forking bishop and knight) costs the piece
    a ply beyond its horizon. It does reject Nxh7 at -100. So this gate removes
    nominations that provably lose material, and that is ALL it does.

    It is deliberately kept as the cheap first pass -- a board-only check needs
    no engine and answers the objective's own question, "is there material to
    be won here" -- but it is no longer the last word. Whether the surviving
    nomination is a move worth asking a student to find is settled by
    `endorse_target`, which does reject the Nxe4 case (354cp below the best
    move at depth 18, measured in the prod container 2026-12-09).
    """
    if not fen or not moves:
        return []
    import chess

    from services.tactic_payoff import MIN_TACTIC_GAIN_CP, forced_material_gain

    try:
        board = chess.Board(str(fen))
    except ValueError:
        return []

    kept: List[str] = []
    for uci in moves:
        try:
            move = chess.Move.from_uci(uci)
        except ValueError:
            continue
        gain = forced_material_gain(board, move,
                                    give_up_below=MIN_TACTIC_GAIN_CP)
        if gain is not None and gain >= MIN_TACTIC_GAIN_CP:
            kept.append(uci)
    return kept


# ---------------------------------------------------------------------------
# does the nominated target actually serve the lesson?
# ---------------------------------------------------------------------------
# Reviewer, 2026-12-09: removing the false sentence "Nxe4 wins material" left
# an inferior teaching TARGET behind. A detector nomination is a nomination.
# Whether going and finding that move is worth a student's time is a question
# about the position, and the engine is what answers it.
#
# These three numbers are not new thresholds:
#
#   depth 16   `candidate_quality` records the measurement behind using 18 for
#              ranking alternatives (two moves 14cp apart at depth 12 were
#              56cp apart at 18, with a different move best), so 12 is unsafe
#              for exactly this job. Measured on the reviewer's position in the
#              prod container on 2026-12-09, nice 19, multipv 8: depth 12
#              0.40s, 14 0.77s, 16 0.78s, 18 2.15s. The verdict here is the
#              same at every one of those depths -- the nomination sits 245cp
#              (d12) to 357cp (d16) below the best move -- so this takes the
#              deepest search that stays under a second rather than paying
#              2.15s per position to reach the same answer.
#   margin     COMPARATIVE_CP_FLOOR, the floor this codebase already uses for
#              "the engine calls this an error" (is_critical is set by
#              cp_loss >= 100). A move that far below the best move is one the
#              engine would mark as a mistake if the student played it, and
#              asking a student to go and find a move the engine would mark as
#              a mistake is the defect being fixed. Not a new number.
#   budget     at most this many positions get an engine search in one request,
#              so a slow box cannot turn the sidebar into a stall. The
#              remaining candidates keep their turn on a later request.
PRACTICE_ENGINE_DEPTH = 16
PRACTICE_ENGINE_MULTIPV = 8
ENGINE_CHECK_BUDGET = 3


def endorse_target(fen: Optional[str], nominations: Sequence[str],
                   played_uci: Optional[str] = None, *,
                   engine: Any = None,
                   depth: int = PRACTICE_ENGINE_DEPTH) -> Dict[str, Any]:
    """Ask the engine whether these nominations are worth going to find.

    No new prover and no new engine wrapper: this is `candidate_quality`,
    the module the Judgment rows already use for "what were the other
    choices worth". It is mover-relative by `score.pov(board.turn)`, keeps a
    mate separate from a centipawn score, and abstains with a stated reason.

    A nomination is endorsed when it is within `COMPARATIVE_CP_FLOOR` of the
    engine's best move in that position. The comparison runs on
    `Candidate.order_key()` rather than `loss_of()` on purpose: order_key
    puts a mate beyond any centipawn value, so mate-vs-mate compares as a
    couple of points apart (the mate_in_one branch keeps working) while
    mate-vs-centipawns comes out astronomically apart (a quiet move is not
    endorsed when mate is on the board). `loss_of()` returns None the moment
    either side is a mate, which would read as "cannot tell" for a case the
    ranking answers perfectly well.

    Returns a dict, never raises:

        status    "endorsed"   at least one nomination survived
                  "rejected"   the engine scored every nomination too far
                               below the best move to ask for
                  "unavailable" no engine, or it declined to answer
        endorsed  the nominations that survived, best first
        accepted  every move the engine rates within the margin of its best,
                  which is what makes "a different good move" gradeable as
                  right instead of wrong
        best      the engine's first choice
        ranking   every move the search scored, each with the comparable
                  `order` the margin test itself uses. This exists so the
                  grader can be truthful about the move the STUDENT played
                  without spending a second search: inside the margin, below
                  it, or never scored at all are three different things to
                  say, and the last one is not evidence of a bad move.
        detail    plain words naming what happened, for the evidence trail

    "unavailable" is NOT a pass. A target that cannot be checked does not get
    served; the caller abstains, which is what the reviewer asked for when
    the lesson cannot be supported.
    """
    out: Dict[str, Any] = {
        "status": "unavailable", "endorsed": [], "accepted": [],
        "best": None, "ranking": [], "depth": depth,
        "margin_cp": COMPARATIVE_CP_FLOOR, "detail": "",
    }
    if not fen or not nominations:
        out["detail"] = "nothing to check"
        return out

    import chess

    from services.candidate_quality import compute, open_analysis_engine

    try:
        board = chess.Board(str(fen))
    except ValueError:
        out["detail"] = "the position does not parse"
        return out

    own_engine = None
    try:
        if engine is None:
            own_engine = engine = open_analysis_engine()
        quality = compute(board, engine, depth=depth,
                          multipv=PRACTICE_ENGINE_MULTIPV,
                          played_uci=played_uci)
    except Exception as exc:                                   # noqa: BLE001
        out["detail"] = "the engine could not be reached: %s" % (str(exc)[:120],)
        return out
    finally:
        if own_engine is not None:
            try:
                own_engine.quit()
            except Exception:                                  # noqa: BLE001
                pass

    if not quality.available:
        out["detail"] = str(quality.abstain_reason or "the engine abstained")
        return out

    best = quality.best
    out["depth"] = quality.depth or depth
    out["best"] = {"uci": best.uci, "san": best.san}
    bar = best.order_key() - COMPARATIVE_CP_FLOOR
    # `order` is `Candidate.order_key()` -- mates beyond any centipawn value,
    # bigger is better for the mover. Carried out of here so that nothing
    # downstream has to reimplement the mate-safe comparison.
    out["ranking"] = [{"uci": c.uci, "san": c.san, "cp": c.cp,
                       "mate_in": c.mate_in, "rank": c.rank,
                       "order": c.order_key()}
                      for c in quality.candidates]
    out["accepted"] = [{"uci": c.uci, "san": c.san}
                       for c in quality.candidates if c.order_key() >= bar]

    endorsed = [{"uci": c.uci, "san": c.san} for c in quality.candidates
                if c.order_key() >= bar
                and c.uci.lower() in {str(n).lower() for n in nominations}]
    if endorsed:
        out["status"] = "endorsed"
        out["endorsed"] = endorsed
        out["detail"] = ("the engine rates %s with its own best move (%s)"
                         % (endorsed[0]["san"], best.san))
        return out

    out["status"] = "rejected"
    gaps = []
    for uci in nominations:
        cand = quality.by_uci(str(uci).lower())
        if cand is None:
            gaps.append("%s is not among the engine's top %d moves"
                        % (uci, PRACTICE_ENGINE_MULTIPV))
        else:
            gaps.append("%s is %dcp below %s"
                        % (cand.san, best.order_key() - cand.order_key(),
                           best.san))
    out["detail"] = "; ".join(gaps)
    return out


OBJECTIVES: Dict[str, PracticeObjective] = {
    "piece_safety": PracticeObjective(
        topic_key="piece_safety",
        question=("Before you commit, ask whether they can take the piece you "
                  "just moved. Find a move that leaves nothing of yours hanging."),
        selector={"destination_safety_exact.fires": True},
        target_moves=_ds_targets,
    ),
    "missed_tactic": PracticeObjective(
        topic_key="missed_tactic",
        question=("Look for what you can win here before anything else. There "
                  "is something in this position."),
        selector={"$or": [
            {"tactic_opportunity.free_material.coachable": True},
            {"tactic_opportunity.mate_in_one.coachable": True},
        ]},
        target_moves=_tactic_targets,
    ),
    "opponent_threats": PracticeObjective(
        topic_key="opponent_threats",
        question=("Before you get on with your own plan, look at what they are "
                  "threatening. Find a move that deals with it."),
        selector={"ignored_opponent_threat": True},
        target_moves=_threat_targets,
    ),
}

# One stored objective is served by another objective's practice, because the
# practice is what there is evidence for.
#
# king_safety -> opponent_threats. The owner's own account carries a
# king_safety focus and was handed an objective with no practice, which is why
# this exists. The alias is one-way and explicit: the focus keeps its stored
# spelling, and the practice the student is handed carries the topic_key of
# the objective that is actually being graded ("opponent_threats"), so the
# attempt row, the grader and the question all agree on what was measured.
#
# Nothing here claims king_safety and threat-answering are the same concept.
# The claim is narrower and is the one the evidence supports: of the things
# this codebase can prove about a position, failing to answer a concrete
# threat is the one a student working on their king's safety can practise.
OBJECTIVE_ALIASES = {
    "king_safety": "opponent_threats",
}

# Objectives that are stored and real but have nothing to practise on a board.
# The reason travels with the refusal so a surface can say the true thing
# instead of inventing a position.
#
# king_safety left this map on 2026-12-09: it resolves through
# OBJECTIVE_ALIASES now. Its old refusal was accurate about shipped king-safety
# detectors and is still the reason there is no king-safety prover -- see
# memory/project_focus_can_be_plannable_but_untrainable.md -- but "no practice
# at all" was a release blocker, and `ignored_opponent_threat` is a live
# primitive about the same half of the game.
NO_BOARD_SOURCE = {
    "time_management": ("not_a_board_objective",
                        "How long a move took is not a decision a position can "
                        "put back in front of the student."),
}


def practice_objective_for(topic_key: Optional[str]) -> Optional[PracticeObjective]:
    """The objective to practise for a stored topic_key, aliases resolved."""
    key = str(topic_key or "")
    key = OBJECTIVE_ALIASES.get(key, key)
    return OBJECTIVES.get(key)


# The error label this codebase already uses: is_critical is set by
# cp_loss >= 100, so a decision at or above it is one the engine already
# called an error. Not a new threshold -- the existing one.
COMPARATIVE_CP_FLOOR = 100


def student_went_for_the_same_target(row: Mapping[str, Any]) -> bool:
    """Did the move played already go for the square the chance goes to?

    Caught by hand-checking a served board. In
    `5rk1/1ppq2p1/3Rp2p/p3p3/P3Pn2/N1P2N1P/1PQ2BP1/6K1 b - - 0 23` the
    student played Qxd6 (d7d6), taking White's rook. The proved chance was
    c7d6 -- the PAWN taking the same rook. The engine is right that the
    queen capture cost 144cp, but "there is a move here that wins material
    and I would like you to find it" tells a student who has just taken a
    rook that they missed winning material. They did not. The lesson in
    that position is which capture to choose, which is not this objective.

    Compared on destination squares only: the board, no engine. The square
    is the last two characters of the UCI, which holds for a promotion too
    (`c7c8q` -> `c8`).

    THIS IS A CONSERVATIVE SAFEGUARD, NOT A PROOF OF RELEVANCE. Reviewer,
    2026-12-08, and it is worth stating plainly so nobody later mistakes it
    for one. Passing this check does NOT establish that the position is a
    good lesson for its objective. It rules out one specific way of being
    wrong -- telling a student they missed material they had already taken.
    Other ways remain open and are not covered here, for example a chance
    on a different square that the student's move defended against anyway,
    or a "win" that a student at this level could not reasonably be asked
    to see. Those need their own evidence if and when they are worth
    handling; do not read a pass here as the position being justified.
    """
    played = row.get("move_uci")
    if not isinstance(played, str) or len(played) < 4:
        return False
    landed_on = played[2:4]
    for uci in _tactic_targets(row) or []:
        if len(uci) >= 4 and uci[2:4] == landed_on:
            return True
    return False


def comparative_claim_holds(objective_key: str,
                            row: Mapping[str, Any]) -> Tuple[bool, str]:
    """Does the evidence support asking the student to find something better?

    Proving that SOME move wins material does not prove the move they played
    was a mistake. The position picked for a real account had the student
    taking the opponent's queen, so a sentence implying an oversight would
    have been an unsupported comparison -- the engine happened to agree there
    (cp_loss 431, from a winning -476 to a level -45), but nothing in the
    selection was checking that.

    So the comparison is checked against evidence already stored on the row:

      missed_tactic  the engine's own verdict on the move played must reach
                     the error label, and the position must not be one where
                     the score is already beyond material talk (the shared
                     helper, because mate scores inflate cp_loss and 13-17%
                     of "errors" left the player still winning).

      piece_safety   the detector proves the destination could be taken and
                     the exchange loses material. That IS the comparison --
                     it is a claim about the move played, not about a rival
                     move -- so it needs no second gate.

      opponent_threats  the stored field is already a claim about the move
                     played ("they threatened something and this reply did
                     not hold"), so it needs no rival move either. It is
                     held to the same error label and the same
                     already-decided guard as missed_tactic, because its own
                     bar is lower than the error label: `_is_good_enough`
                     lets the field fire from cp_loss 50, and a position
                     where the reply cost less than the error label is not
                     one to put back in front of a student.
    """
    if objective_key == "piece_safety":
        fact = row.get("destination_safety_exact") or {}
        loss = fact.get("net_material_loss_cp")
        if not isinstance(loss, (int, float)) or loss <= 0:
            return False, "no_proved_material_loss"
        return True, "destination_loses_material"

    if objective_key == "missed_tactic":
        from services.caption_pipeline import _position_already_decided

        cp_loss = row.get("cp_loss")
        if not isinstance(cp_loss, (int, float)):
            return False, "no_engine_verdict_on_the_move_played"
        if abs(float(cp_loss)) < COMPARATIVE_CP_FLOOR:
            return False, "move_played_cost_nothing"
        if _position_already_decided(row.get("eval_after")):
            return False, "position_already_decided"
        if student_went_for_the_same_target(row):
            return False, "student_went_for_the_same_target"
        return True, "engine_verdict_supports_the_comparison"

    if objective_key == "opponent_threats":
        from services.caption_pipeline import _position_already_decided

        if row.get("ignored_opponent_threat") is not True:
            return False, "no_proved_ignored_threat"
        cp_loss = row.get("cp_loss")
        if not isinstance(cp_loss, (int, float)):
            return False, "no_engine_verdict_on_the_move_played"
        if abs(float(cp_loss)) < COMPARATIVE_CP_FLOOR:
            return False, "move_played_cost_nothing"
        if _position_already_decided(row.get("eval_after")):
            return False, "position_already_decided"
        return True, "the_reply_played_did_not_hold"

    return False, "objective_not_mapped"


# ---------------------------------------------------------------------------
# selecting a situation
# ---------------------------------------------------------------------------
def position_reference(game_id: Any, move_number: Any) -> str:
    """The resolvable reference `training_solve_attempts.position_id` uses.

    Existing rows are already in this form (`game_7bdc02d0c35b_m29`), so an
    attempt written here joins back to a game and a move without a migration.

    Production holds two game_id spellings: measured 2026-12-08, 661 of
    27,665 games (2.4%) already carry a `game_` prefix and the rest are bare
    UUIDs. The prefix is stripped before it is added, or the same move would
    get two different references and be served twice.
    """
    ident = str(game_id or "")
    if ident.startswith("game_"):
        ident = ident[len("game_"):]
    return f"game_{ident}_m{move_number}"


def _side_to_move(fen: Optional[str]) -> Optional[str]:
    """Whose move it is in the stored position, read off the FEN itself.

    The student's own colour is on the row too, but the practice board has to
    be set from the position, and a row whose colour and FEN disagree would
    open the board for the wrong player.
    """
    parts = str(fen or "").split(" ")
    if len(parts) < 2:
        return None
    return {"w": "white", "b": "black"}.get(parts[1])


# How long a position rests before the coach will use it again. Solving it
# once is not finishing with it -- a coach comes back to the same moment
# later to see whether it stuck. Getting it wrong brings it back sooner,
# because that is the one still worth working on. These are coaching
# intervals, not thresholds: nothing is measured against them.
REST_AFTER_MET_DAYS = 30
# Solving it after being told where to look is not the same as solving it.
# The student has not yet shown they can find this alone, so the position
# comes back sooner than one they found unaided.
REST_AFTER_ASSISTED_MET_DAYS = 7
REST_AFTER_MISSED_DAYS = 3
REST_AFTER_UNMEASURED_DAYS = 1


def _as_datetime(value: Any) -> Optional["datetime"]:
    from datetime import datetime, timezone

    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    return None


async def _attempt_history(db, user_id: str) -> Dict[str, Dict[str, Any]]:
    """Per position: when it was last practised and how it went.

    Keeps the most recent attempt per position. Older rows have no
    `verdict` (they predate this surface); those rest the shortest time,
    which is the safe direction -- offering an old position again costs a
    student nothing, while hiding one forever removes a lesson.
    """
    history: Dict[str, Dict[str, Any]] = {}
    try:
        cursor = db.training_solve_attempts.find(
            {"user_id": user_id},
            {"_id": 0, "position_id": 1, "verdict": 1, "solved": 1,
             "attempted_at": 1, "objective_key": 1, "assistance": 1})
        async for row in cursor:
            ref = row.get("position_id")
            if not ref:
                continue
            when = _as_datetime(row.get("attempted_at"))
            prior = history.get(ref)
            if prior is not None:
                prior_when = prior.get("at")
                if prior_when is not None and (when is None or when <= prior_when):
                    continue
            verdict = row.get("verdict")
            if verdict is None and row.get("solved") is not None:
                verdict = "met" if row.get("solved") else "not_met"
            history[ref] = {"at": when, "verdict": verdict,
                            "assistance": row.get("assistance"),
                            "objective_key": row.get("objective_key")}
    except Exception as exc:  # pragma: no cover - store unavailable
        logger.warning("objective_practice: could not read attempt history (%s)",
                       str(exc)[:120])
    return history


def position_is_resting(entry: Optional[Mapping[str, Any]],
                        now: Optional["datetime"] = None) -> bool:
    """True while a position is too recent to put in front of the student."""
    from datetime import datetime, timedelta, timezone

    if not entry:
        return False
    when = entry.get("at")
    if when is None:
        # Practised at an unknown time. Rest it for the shortest interval
        # rather than forever.
        return True
    verdict = entry.get("verdict")
    if verdict == "met":
        days = (REST_AFTER_ASSISTED_MET_DAYS
                if entry.get("assistance") == ASSIST_HINT
                else REST_AFTER_MET_DAYS)
    elif verdict in ("not_met", "sound_alternative"):
        # A sound alternative rests like a miss, NOT like a met. The student
        # played good chess and still has not shown they found what this
        # position is about, so the position comes back soon rather than
        # going away for a month on the strength of a move that answered a
        # different question.
        days = REST_AFTER_MISSED_DAYS
    else:
        days = REST_AFTER_UNMEASURED_DAYS
    now = now or datetime.now(timezone.utc)
    return (now - when) < timedelta(days=days)


def _refusal(reason: str, detail: str, topic_key: Optional[str] = None) -> Dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "has_practice": False,
        "topic_key": topic_key,
        "reason": reason,
        "detail": detail,
    }


async def select_practice_situation(db, user_id: str,
                                    focus: Optional[Mapping[str, Any]] = None
                                    ) -> Dict[str, Any]:
    """One position from this student's own games for their current objective.

    Returns either a situation or a refusal naming why there is none. It never
    returns a position for an objective it cannot grade, and never invents one
    when the student has no qualifying decision on record.

    `focus` may be passed in by a caller that has already read the bundle; it
    is read through services.focus_bridge otherwise, which is the one
    canonical reader for "what is this player working on".
    """
    if focus is None:
        try:
            from services.focus_bridge import get_active_focus_bundle
            focus = await get_active_focus_bundle(db, user_id)
        except Exception as exc:
            logger.warning("objective_practice: focus read failed (%s)", str(exc)[:120])
            return _refusal("focus_unavailable",
                            "Could not read what this student is working on.")

    topic_key = (focus or {}).get("topic_key")
    if not topic_key:
        return _refusal("no_objective",
                        "This student has no active objective to practise.")

    if topic_key in NO_BOARD_SOURCE:
        reason, detail = NO_BOARD_SOURCE[topic_key]
        return _refusal(reason, detail, topic_key)

    objective = practice_objective_for(topic_key)
    if objective is None:
        return _refusal("objective_not_mapped",
                        f"No practice situation is defined for {topic_key}.",
                        topic_key)

    query = {
        "user_id": user_id,
        "fen_before": {"$type": "string"},
        **objective.selector,
    }
    projection = {
        "_id": 0, "fen_before": 1, "move_san": 1, "move_uci": 1, "game_id": 1,
        "move_number": 1, "ply": 1, "color": 1, "phase": 1, "cp_loss": 1,
        "destination_safety_exact": 1, "tactic_opportunity": 1,
        # Read by `comparative_claim_holds` for opponent_threats: the selector
        # matched on it, but the relevance check reads the row, not the query,
        # and a projection that drops it would skip every row it matched.
        "ignored_opponent_threat": 1,
        # `eval_after` was ALREADY read by the missed_tactic branch of
        # `comparative_claim_holds` and was never projected, so
        # `_position_already_decided` -- which fails open on a missing number
        # -- has been inert on this path since it was written. Added here
        # because the opponent_threats branch needs the same guard; the
        # missed_tactic guard starts working as a side effect, which is the
        # behaviour its own test already asserts.
        "eval_after": 1,
    }
    try:
        rows = await db.move_observations.find(query, projection).sort(
            "derived_at", -1).to_list(length=CANDIDATE_LIMIT)
    except Exception as exc:
        logger.warning("objective_practice: observation read failed (%s)", str(exc)[:120])
        return _refusal("observations_unavailable",
                        "Could not read this student's own decisions.", topic_key)

    if not rows:
        return _refusal("no_qualifying_position",
                        "This student has no recorded decision this objective "
                        "is about.", topic_key)

    history = await _attempt_history(db, user_id)
    skipped_served = 0
    skipped_unprovable = 0
    skipped_irrelevant = 0
    skipped_no_threat = 0
    shortlist: List[Tuple[Mapping[str, Any], str, List[str], str]] = []
    for row in rows:
        ref = position_reference(row.get("game_id"), row.get("move_number"))
        if position_is_resting(history.get(ref)):
            skipped_served += 1
            continue
        targets = objective.target_moves(row)
        if objective.topic_key == "missed_tactic":
            # Served to the student as a move to go and find, so it has to pay
            # off against the opponent's best reply and not merely be
            # unrecaptured on its square. The detector's own list does not
            # establish that, and the difference reached a student as a false
            # sentence on 2026-12-09.
            targets = _moves_that_actually_win(row.get("fen_before"),
                                               targets or [])
            if not targets:
                # The row qualified on one branch but carries no provable move;
                # nothing to ask the student for.
                skipped_unprovable += 1
                continue
        if objective.topic_key == "opponent_threats":
            # The position is graded by running an existing threat prover on
            # whatever the student plays, so a position that prover cannot
            # read is a position with no verdict. Checked here, before the
            # student ever sees it, rather than discovered at grading time.
            # Board only, no engine.
            if _nameable_threat(row.get("fen_before")) is None:
                skipped_no_threat += 1
                continue
        holds, why = comparative_claim_holds(objective.topic_key, row)
        if not holds:
            # The objective's own detector fired, but the evidence does not
            # support asking this student to find something better HERE.
            skipped_irrelevant += 1
            continue
        if not targets:
            # piece_safety nominates no move at all -- it is graded by running
            # the prover on whatever the student plays -- so there is no target
            # to put to the engine. Its claim is about the move that WAS made.
            return _situation(objective, row, ref, targets, why, focus)
        # A nominated move is a nomination. Whether it is worth going to find
        # is a question about the position, so it waits for the engine.
        shortlist.append((row, ref, list(targets), why))

    # The engine pass. One search per position, at most ENGINE_CHECK_BUDGET of
    # them, in a worker thread so a slow box cannot hold up the event loop.
    skipped_inferior = 0
    engine_unavailable = ""
    if shortlist:
        checked = await asyncio.to_thread(_endorse_shortlist,
                                          shortlist[:ENGINE_CHECK_BUDGET])
        for (row, ref, targets, why), verdict in zip(shortlist, checked):
            if verdict["status"] == "endorsed":
                endorsed = [e["uci"] for e in verdict["endorsed"]]
                logger.info("objective_practice: engine endorsed %s for %s (%s)",
                            endorsed[0], ref, verdict["detail"])
                return _situation(objective, row, ref, endorsed, why, focus,
                                  endorsement=verdict)
            if verdict["status"] == "rejected":
                skipped_inferior += 1
                logger.info("objective_practice: engine rejected %s for %s (%s)",
                            targets, ref, verdict["detail"])
            else:
                engine_unavailable = verdict["detail"]
                logger.warning("objective_practice: no engine verdict for %s (%s)",
                               ref, verdict["detail"])
                break

    # Several different reasons the loop can fall through, and they are not the
    # same thing to say. "Already practised" is progress; "nothing provable"
    # is a gap in the evidence, and reporting the first when the second is
    # true would hide it.
    if engine_unavailable:
        # Not a pass. A target nobody checked does not get served.
        return _refusal("engine_unavailable",
                        "Could not check with the engine whether the move on "
                        "offer here is worth finding, so no position is set. "
                        "(%s)" % (engine_unavailable[:160],), topic_key)
    if skipped_inferior and not (skipped_served or skipped_unprovable
                                 or skipped_irrelevant or skipped_no_threat):
        return _refusal("no_endorsed_target",
                        "The moves nominated for this objective are not ones "
                        "the engine would ask for in those positions, so there "
                        "is nothing worth practising yet.", topic_key)
    if skipped_served and not (skipped_unprovable or skipped_irrelevant
                               or skipped_inferior or skipped_no_threat):
        return _refusal("all_positions_resting",
                        "Every position this objective is about was practised "
                        "recently. They come back round once they have rested.",
                        topic_key)
    if skipped_unprovable and not (skipped_served or skipped_inferior
                                   or skipped_no_threat):
        return _refusal("no_provable_target",
                        "The decisions on record for this objective name no "
                        "move that can be proved, so there is nothing to ask "
                        "for.", topic_key)
    if skipped_no_threat and not (skipped_served or skipped_unprovable
                                  or skipped_irrelevant or skipped_inferior):
        # Said as its own reason rather than folded into "no provable move":
        # the decisions ARE on record and the student did fail to answer
        # something. What is missing is a threat the grader can name in that
        # position, which is a gap in what this module can prove and not a
        # sign the student has nothing to work on.
        return _refusal("no_nameable_threat",
                        "The decisions on record for this objective are in "
                        "positions where nothing can be named as the threat, "
                        "so there would be no way to judge an answer.",
                        topic_key)
    if skipped_irrelevant and not (skipped_served or skipped_unprovable
                                   or skipped_inferior or skipped_no_threat):
        return _refusal("no_relevant_position",
                        "The decisions on record for this objective do not "
                        "support asking the student to find something better.",
                        topic_key)
    detail = (f"Of {len(rows)} recorded decisions, {skipped_served} were "
              f"recently practised, {skipped_unprovable} name no provable "
              f"move, {skipped_irrelevant} do not support the comparison "
              f"and {skipped_inferior} name a move the engine would not "
              f"ask for.")
    if skipped_no_threat:
        detail += (f" A further {skipped_no_threat} are in positions where "
                   f"nothing can be named as the threat.")
    return _refusal("no_unserved_provable_position", detail, topic_key)


def _endorse_shortlist(entries: Sequence[Tuple[Mapping[str, Any], str,
                                               List[str], str]]
                       ) -> List[Dict[str, Any]]:
    """Endorse candidates in order, on ONE engine, stopping at the first pass.

    Sync on purpose: the engine is a sync subprocess and the caller hands this
    to a worker thread. The engine is opened once for the whole shortlist
    rather than per position, and closed whatever happens.
    """
    from services.candidate_quality import open_analysis_engine

    results: List[Dict[str, Any]] = []
    engine = None
    try:
        engine = open_analysis_engine()
    except Exception as exc:                                   # noqa: BLE001
        return [{"status": "unavailable", "endorsed": [], "accepted": [],
                 "best": None, "depth": PRACTICE_ENGINE_DEPTH,
                 "margin_cp": COMPARATIVE_CP_FLOOR,
                 "detail": "no analysis engine could be opened: %s"
                           % (str(exc)[:120],)}]
    try:
        for row, _ref, targets, _why in entries:
            verdict = endorse_target(row.get("fen_before"), targets,
                                     row.get("move_uci"), engine=engine)
            results.append(verdict)
            if verdict["status"] in ("endorsed", "unavailable"):
                break
    finally:
        try:
            engine.quit()
        except Exception:                                      # noqa: BLE001
            pass
    return results


def _situation(objective: PracticeObjective, row: Mapping[str, Any], ref: str,
               targets: Optional[Sequence[str]], why: str,
               focus: Optional[Mapping[str, Any]],
               endorsement: Optional[Mapping[str, Any]] = None
               ) -> Dict[str, Any]:
    """The situation handed to the student, once it has earned being served."""
    recall = _recall(objective.topic_key, row)
    accepted = list((endorsement or {}).get("accepted") or [])
    return {
        "schema_version": SCHEMA_VERSION,
        "has_practice": True,
        "topic_key": objective.topic_key,
        "position_id": ref,
        "fen": row.get("fen_before"),
        "to_move": _side_to_move(row.get("fen_before")),
        "student_color": row.get("color"),
        "question": objective.question,
        "recall": recall["text"],
        "recall_verified": recall["verified"],
        "played_before": row.get("move_san"),
        "played_before_uci": row.get("move_uci"),
        "target_moves": list(targets or []),
        # Other moves the engine rates alongside its best. A student who
        # finds one of these is told it is a good move -- and not told they
        # have shown the objective, which is a different claim.
        "accepted_moves": accepted,
        # Every move the search scored, with the comparable `order`. The
        # grader reads it to tell "measured and behind" from "never scored",
        # instead of calling an unscored move bad.
        "ranking": list((endorsement or {}).get("ranking") or []),
        "relevance": why,
        "engine_check": endorsement or None,
        "source": {
            "game_id": row.get("game_id"),
            "move_number": row.get("move_number"),
            "ply": row.get("ply"),
            "phase": row.get("phase"),
        },
        "instruction_text": (focus or {}).get("instruction_text"),
    }


# ---------------------------------------------------------------------------
# grading one attempt
# ---------------------------------------------------------------------------
def grade_attempt(situation: Mapping[str, Any], move: str) -> Dict[str, Any]:
    """Judge the student's move against the objective, and say it in two lines.

    Four verdicts, and the distinction between the first two is the whole
    point of the third reviewer correction:

      "met"                the student did the thing the objective is about
      "sound_alternative"  they played a good move, and it is NOT evidence
                           that they found what this position was about.
                           Appreciated, recorded, and never counted as the
                           concept having been shown: `attempt_record` leaves
                           `solved` False and `position_is_resting` brings the
                           position back on the shorter interval.
      "not_met"            the objective was not shown here
      "unmeasured"         nothing here can grade this move. A real answer:
                           for piece safety the prover declines a pawn or king
                           move, because the concept is about a knight,
                           bishop, rook or queen walking onto a square that
                           can take it. Saying nothing beats grading on
                           something else.

    No fifth verdict, and `opponent_threats` does not get one: it uses "met",
    "not_met" and "unmeasured". It has no "sound_alternative" because that
    verdict exists to appreciate a move the engine rates alongside its best
    when the student missed the one nominated move -- and this objective
    nominates no move and spends no engine search, so there is no band to be
    inside. A move that answers the threat IS "met" however it does it.
    """
    topic_key = situation.get("topic_key")
    fen = situation.get("fen")
    played = str(move or "").strip()

    if topic_key == "piece_safety":
        from services.destination_safety_detector import (
            grade_destination_safety_candidate)
        graded = grade_destination_safety_candidate(fen, played)
        status = graded.get("status")
        square = graded.get("destination")
        piece = graded.get("moved_piece")
        if status == "pass":
            return {
                "verdict": "met",
                "coaching": (f"Your {piece} is safe on {square}. Nothing of "
                             f"yours can be taken there."),
                "evidence": graded,
            }
        if status == "fail":
            loss = graded.get("net_material_loss_cp")
            return {
                "verdict": "not_met",
                "coaching": (f"They can take your {piece} on {square}, and you "
                             f"do not get it back. Check what guards a square "
                             f"before you put a piece on it."),
                "evidence": graded,
                "net_material_loss_cp": loss,
            }
        return {
            "verdict": "unmeasured",
            "coaching": ("That is not the kind of move this check is about. "
                         "It looks at a knight, bishop, rook or queen moving "
                         "onto a square the opponent can take it on."),
            "evidence": graded,
        }

    if topic_key == "opponent_threats":
        # Graded by an existing prover, on the board, with no engine: the
        # named threat from `describe_threat` and `threat_is_answered`, the
        # pair shipped with services/defensive_move_puzzle_proof.py. Nothing
        # new is built here and nothing is searched, so this stays safe to
        # call from a request the way the piece_safety grader already is.
        #
        # WHAT A "met" HERE DOES AND DOES NOT MEAN. It means: the threat this
        # prover named is answered by the move played, and the opponent has no
        # mate in one afterwards. It does NOT mean the move is the best move,
        # that it is a good move, or that nothing else on the board is left
        # loose -- the prover checks the named threat and the mate probe, and
        # nothing wider. So the coaching says the threat was dealt with and
        # claims no more than that.
        import chess

        threat = _nameable_threat(fen)
        if threat is None:
            return {"verdict": "unmeasured",
                    "coaching": ("I cannot name what they are threatening "
                                 "here, so I will not mark your move either "
                                 "way."),
                    "evidence": {"reason": "no_nameable_threat",
                                 "measured": False}}
        normalised = _as_uci(fen, played)
        if not normalised:
            return {"verdict": "unmeasured",
                    "coaching": ("That is not a legal move in this position, "
                                 "so there is nothing for me to judge."),
                    "evidence": {"reason": "move_not_legal_here",
                                 "threat": threat, "measured": False}}
        from services.defensive_move_puzzle_proof import threat_is_answered
        try:
            answered = threat_is_answered(chess.Board(str(fen)),
                                          chess.Move.from_uci(normalised),
                                          threat)
        except Exception as exc:                               # noqa: BLE001
            logger.warning("objective_practice: threat prover failed (%s)",
                           str(exc)[:120])
            return {"verdict": "unmeasured",
                    "coaching": ("I could not check this one, so I will not "
                                 "mark your move either way."),
                    "evidence": {"reason": "prover_unavailable",
                                 "threat": threat, "measured": False}}
        square = threat.get("threat_square")
        evidence = {"threat": threat, "played": normalised, "measured": True,
                    "threat_answered": bool(answered)}
        if answered:
            return {"verdict": "met",
                    "coaching": (f"That deals with the threat on {square}. "
                                 f"Asking what they are threatening before you "
                                 f"carry on is the habit."),
                    "evidence": evidence}
        return {"verdict": "not_met",
                "coaching": (f"The threat on {square} is still there after "
                             f"that. Look for a move that takes it away "
                             f"before you carry on with your own plan."),
                "evidence": evidence}

    if topic_key == "missed_tactic":
        targets = [str(t).lower() for t in (situation.get("target_moves") or [])]
        if not targets:
            return {"verdict": "unmeasured",
                    "coaching": ("I cannot prove what wins here, so I will not "
                                 "mark your move either way."),
                    "evidence": {"reason": "no_provable_target"}}
        normalised = _as_uci(fen, played)
        if normalised and normalised.lower() in targets:
            return {"verdict": "met",
                    "coaching": ("That is the one. You found what the position "
                                 "was offering."),
                    "evidence": {"matched": normalised, "targets": targets}}
        shown = _as_san(fen, targets[0]) or targets[0]
        ranking = {str(m.get("uci") or "").lower(): m
                   for m in (situation.get("ranking") or [])
                   if isinstance(m, Mapping)}
        mine = ranking.get((normalised or "").lower())
        target_entry = ranking.get(targets[0])
        # A different good move is good chess, and it is NOT a demonstration
        # that the student found what this position was about. Appreciated
        # without claiming the concept landed -- the reviewer's distinction,
        # 2026-12-09. "Among the best" is what the margin actually licenses;
        # two moves inside a 100cp band are NOT thereby equally good, so
        # nothing here says they are.
        accepted = {str(m.get("uci") or "").lower(): m.get("san")
                    for m in (situation.get("accepted_moves") or [])
                    if isinstance(m, Mapping)}
        if normalised and normalised.lower() in accepted:
            return {"verdict": "sound_alternative",
                    "coaching": (f"Good move — the engine has it among the "
                                 f"best here. What I was watching for was "
                                 f"{shown}, so let us come back to that one."),
                    "evidence": {"matched": normalised,
                                 "matched_as": "accepted_alternative",
                                 "objective_demonstrated": False,
                                 "targets": targets,
                                 "accepted": sorted(accepted)}}

        # Three different states, and they must not be collapsed into one
        # sentence. The old wording said "yours may well be playable too"
        # whatever the student played -- misleading when the engine HAS
        # measured their move and put it behind, and the only honest thing to
        # say when it has not measured it at all. A move the search never
        # scored is not evidence of a bad move.
        evidence = {"played": normalised or played, "targets": targets}
        if mine is not None and target_entry is not None:
            behind = int(target_entry.get("order") or 0) - int(mine.get("order") or 0)
            evidence["cp_behind_target"] = behind
            evidence["measured"] = True
            if behind >= COMPARATIVE_CP_FLOOR:
                return {"verdict": "not_met",
                        "coaching": (f"{shown} was the move to find here, and "
                                     f"the engine puts yours behind it. That "
                                     f"one gives something away."),
                        "evidence": evidence}
            # Scored, close to the target, but outside the accepted band --
            # which can only happen when the TARGET itself is not the engine's
            # first choice. Playable, not the lesson, and not called a mistake.
            return {"verdict": "not_met",
                    "coaching": (f"Yours is playable here — this one was about "
                                 f"spotting {shown}. Have another look at what "
                                 f"{shown} does."),
                    "evidence": evidence}
        evidence["measured"] = False
        # No judgement of their move, in either direction. The word "mistake"
        # is deliberately absent even in a denial: a sibling test forbids that
        # vocabulary by substring, and a guard that has to understand negation
        # is a weaker guard than one that does not.
        return {"verdict": "not_met",
                "coaching": (f"This position was about spotting {shown}. I "
                             f"have not measured your move, so I am not "
                             f"scoring it either way."),
                "evidence": evidence}

    return {"verdict": "unmeasured",
            "coaching": "",
            "evidence": {"reason": "objective_not_gradeable"}}


def _as_uci(fen: Optional[str], move: str) -> Optional[str]:
    import chess
    try:
        board = chess.Board(str(fen or ""))
    except (ValueError, AssertionError):
        return None
    text = str(move or "").strip()
    try:
        parsed = chess.Move.from_uci(text.lower())
        if parsed in board.legal_moves:
            return parsed.uci()
    except ValueError:
        pass
    try:
        return board.parse_san(text).uci()
    except (ValueError, chess.InvalidMoveError, chess.IllegalMoveError,
            chess.AmbiguousMoveError):
        return None


def _as_san(fen: Optional[str], uci: str) -> Optional[str]:
    import chess
    try:
        board = chess.Board(str(fen or ""))
        return board.san(chess.Move.from_uci(str(uci).lower()))
    except (ValueError, AssertionError, chess.InvalidMoveError,
            chess.IllegalMoveError):
        return None


# ---------------------------------------------------------------------------
# recording the attempt (directive section 9, minimum persistence)
# ---------------------------------------------------------------------------
def attempt_record(user_id: str, situation: Mapping[str, Any], move: str,
                   graded: Mapping[str, Any], *, assistance: str = ASSIST_NONE,
                   seconds: Optional[float] = None,
                   session_id: Optional[str] = None) -> Dict[str, Any]:
    """The row written to `training_solve_attempts`.

    The five things section 9 asks be preserved, named here so the next reader
    can see them: the exact starting position (`fen`), the objective
    (`objective_key`), the source reference (`position_id`, the same
    `game_<id>_m<n>` form existing rows use, so it resolves without a
    migration), the actual attempt (`user_move`), and the assistance provided
    (`assistance`).

    `pattern_type` and `solved` keep their existing meaning so nothing that
    already reads this collection has to change.
    """
    from datetime import datetime, timezone

    verdict = graded.get("verdict")
    return {
        "user_id": user_id,
        "position_id": situation.get("position_id"),
        "user_move": str(move or ""),
        "user_move_uci": _as_uci(situation.get("fen"), move) or str(move or ""),
        # ONLY "met" is solved. A sound alternative is good chess and is not
        # the targeted concept being demonstrated, so it must not land in this
        # field -- `solved` is what the rest of the product counts as "they
        # can do this now" (routes/home.py, routes/player.py). The verdict
        # itself is stored below, so the appreciation is not lost.
        "solved": verdict == "met",
        "time_taken_seconds": seconds if seconds is not None else 0,
        "pattern_type": situation.get("topic_key"),
        "attempted_at": datetime.now(timezone.utc).isoformat(),
        # added by objective_practice.v1
        "schema_version": SCHEMA_VERSION,
        "objective_key": situation.get("topic_key"),
        "fen": situation.get("fen"),
        "verdict": verdict,
        "assistance": assistance,
        "coach_said": graded.get("coaching"),
        "source_game_id": (situation.get("source") or {}).get("game_id"),
        "source_move_number": (situation.get("source") or {}).get("move_number"),
        "coach_session_id": session_id,
    }


__all__ = [
    "ASSIST_HINT",
    "ASSIST_NONE",
    "CANDIDATE_LIMIT",
    "ENGINE_CHECK_BUDGET",
    "NO_BOARD_SOURCE",
    "OBJECTIVES",
    "OBJECTIVE_ALIASES",
    "PRACTICE_ENGINE_DEPTH",
    "SCHEMA_VERSION",
    "SERVED_THREAT_KINDS",
    "PracticeObjective",
    "attempt_record",
    "endorse_target",
    "grade_attempt",
    "position_reference",
    "practice_objective_for",
    "select_practice_situation",
]


# ---------------------------------------------------------------------------
# strengths: what this student actually does well
# ---------------------------------------------------------------------------
# No score, no threshold, no classifier. A coach watching a game appreciates
# a good decision when they see one and says so; these are the stored fields
# that already record a decision going RIGHT, and the coach names the most
# recent real instance. Nothing is ranked and nothing is aggregated into a
# number.
#
# Measured for one real student on 2026-12-08: found the best move in a
# critical moment 297 times, punished an opponent's slip 628, answered a
# threat 2,756, kept a moved piece safe 4,187. `tactical_pattern_executed`
# is on the schema but populated 0 times, so it is not read here.
STRENGTH_KINDS = (
    ("found_best_in_critical", {"found_best_in_critical": True}),
    ("punished_opponent_blunder", {"punished_opponent_blunder": True}),
    ("responded_to_threat", {"responded_to_threat": True}),
    # Only a square where taking wins them nothing (an even trade counts);
    # "move_not_costly" also reads "handled" and includes a piece left to be
    # taken (tester, 14 Dec).
    ("kept_piece_safe", {"destination_safety_exact.outcome": "handled",
                         "destination_safety_exact.reason": "exchange_is_safe"}),
)

STRENGTH_PROJECTION = {
    "_id": 0, "fen_before": 1, "move_san": 1, "move_uci": 1, "game_id": 1,
    "move_number": 1, "phase": 1, "destination_safety_exact": 1,
    "execution_quality": 1, "cp_loss": 1, "evaluation": 1, "ignored_opponent_threat": 1,
}

# A strength kind and the behaviour axis whose rate can back it as a HABIT (18 Dec). One
# good move is praise for that move; "you're good at X" needs his rate to beat players at
# his level (player_behaviour_reading.better_than_peers). found_best_in_critical has no
# calibrated axis (94% median), so it is never a habit.
STRENGTH_AXIS = {"responded_to_threat": "axis:threat_answered",
                 "punished_opponent_blunder": "axis:punished_their_mistake",
                 "kept_piece_safe": "axis:piece_safety"}


def strength_is_a_habit(kind: str, axes: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """His stored rate for this kind, when it beats his band; else None."""
    from services import player_behaviour_reading as pbr

    key = STRENGTH_AXIS.get(kind)
    row = (axes or {}).get(key) if key else None
    if not isinstance(row, Mapping) or not isinstance(row.get("wrong"), int) \
            or not isinstance(row.get("chances"), int):
        return None
    peer_key = (pbr.AXES.get(key) or {}).get("peer_key") or key
    if not pbr.better_than_peers(peer_key, row["wrong"], row["chances"], row.get("band")):
        return None
    return {"rate": row.get("rate"), "peer_rate": row.get("peer_rate"), "chances": row["chances"]}

# How many recent instances of one kind are tried before giving up on it.
STRENGTH_CANDIDATES = 5


def _same_position(a: Any, b: Any) -> bool:
    """The same board and side to move; the move counters do not matter."""
    return (isinstance(a, str) and isinstance(b, str)
            and a.split(" ")[:4] == b.split(" ")[:4])


_CARD_GRADES = ("severity", "severity_canonical")
# Behind by this much (in the stored engine units) the game is long lost, and
# the numbers no longer tell a good move from a bad one: 42.Kf3, which walks
# into mate, read about as lost as the best move did.
LOST_ALREADY = -900


def _student_side(value: Any, fen: Any) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    to_move = str(fen or "").split(" ")[1:2]
    return number if to_move == ["w"] else -number


def _review_calls_it_a_fault(entry: Mapping[str, Any],
                             row: Mapping[str, Any]) -> bool:
    """The grade the game review would give this move, from the stored engine
    numbers, by the review's own grader. Used when the review has not been
    built yet. It knows what the raw drop does not: walking into a forced mate
    is a blunder even when both scores already read as lost."""
    import chess

    from services.caption_pipeline import compute_severity_for_move
    from services.severity import is_fault_grade

    try:
        board = chess.Board(str(row.get("fen_before")))
        move = (chess.Move.from_uci(str(row["move_uci"]).lower())
                if row.get("move_uci") else board.parse_san(str(entry.get("move"))))
        white = board.turn == chess.WHITE

        def mine(value):
            return None if value is None else (value if white else -value)

        grade = compute_severity_for_move(
            cp_loss=int(entry.get("cp_loss") or 0), opp_cp_loss=0,
            is_user=True, is_white=white,
            user_color="white" if white else "black",
            mate_sentinel_eval_cp=mine(entry.get("eval_after")),
            mate_sentinel_eval_before_cp=mine(entry.get("eval_before")),
            user_eval_before_white_pov=entry.get("eval_before"),
            user_eval_after_white_pov=entry.get("eval_after"),
            opp_eval_before=None, opp_eval_after=None,
            board_before=board, played_move=move, prev_move=None,
            full_move_number=board.fullmove_number,
            best_move_san=entry.get("best_move"),
            played_san=board.san(move))
    except Exception as exc:                                  # noqa: BLE001
        logger.info("praise: could not grade the move (%s)", str(exc)[:120])
        return True
    return (is_fault_grade(grade.severity_user_facing)
            or is_fault_grade(grade.severity_canonical))


async def _from_a_variant(db, game_id: Any) -> bool:
    """Racing Kings and the rest are not chess as the coach reads it, and an
    engine run on one grades its moves as if they were (15 Dec 2026: every
    page praised "Rxe3" from a Racing Kings game). The one check is
    services/standard_chess. A game that cannot be read is not praised."""
    from services.standard_chess import is_variant_game

    try:
        game = await db.games.find_one({"game_id": game_id},
                                       {"_id": 0, "pgn": 1, "opening": 1})
    except Exception as exc:
        logger.warning("praise: game read failed (%s)", str(exc)[:120])
        return True
    # A coach game has no row here until it is kept, and is always chess.
    return bool(game) and is_variant_game(game)


async def engine_agrees_it_was_good(db, row: Mapping[str, Any]) -> bool:
    """Praise only a move the engine agrees was good.

    A stored flag is not enough. On 14 Dec 2026 four pages told a student "in
    that game you found Kf3 at the moment it mattered", while the review card
    for the same move called it a blunder: the rook on d2 was left to be taken.
    So the move's own grade, and the grade the game review shows for it, must
    both clear the bar the observations themselves use for a good decision
    (best, excellent, good or brilliant, and under half a pawn lost). When the
    review has no grade for the move, nothing is said: silence beats praise
    nobody checked.

    Release 72 still praised Kf3: the stored grade passed, while the review
    card, graded by the review's own rules, says "Kf3??". So the last word is
    the card's grade, or, before the review is built, the review's grader.
    """
    from services.move_observation_deriver import _is_good_enough as is_good_enough
    from services.severity import is_fault_grade

    own = {"evaluation": row.get("execution_quality"), "cp_loss": row.get("cp_loss")}
    if own["evaluation"] is not None and not is_good_enough(own):
        return False
    if await _from_a_variant(db, row.get("game_id")):
        return False
    try:
        analysis = await db.game_analyses.find_one(
            {"game_id": row.get("game_id")},
            {"_id": 0,
             "stockfish_analysis.move_evaluations.fen_before": 1,
             "stockfish_analysis.move_evaluations.evaluation": 1,
             "stockfish_analysis.move_evaluations.cp_loss": 1,
             "stockfish_analysis.move_evaluations.is_opponent_move": 1,
             "stockfish_analysis.move_evaluations.eval_before": 1,
             "stockfish_analysis.move_evaluations.eval_after": 1,
             "stockfish_analysis.move_evaluations.best_move": 1,
             "stockfish_analysis.move_evaluations.move": 1,
             "decryption_v5_data.fen_before": 1,
             "decryption_v5_data.is_user_move": 1,
             "decryption_v5_data.severity": 1,
             "decryption_v5_data.severity_canonical": 1})
    except Exception as exc:
        logger.warning("engine_agrees_it_was_good: read failed (%s)", str(exc)[:120])
        return False
    moves = ((analysis or {}).get("stockfish_analysis") or {}).get("move_evaluations") or []
    graded = [m for m in moves if not m.get("is_opponent_move")
              and _same_position(m.get("fen_before"), row.get("fen_before"))]
    if not graded or not all(is_good_enough(m) for m in graded):
        return False
    for m in graded:
        for key in ("eval_before", "eval_after"):
            score = _student_side(m.get(key), row.get("fen_before"))
            if score is not None and score <= LOST_ALREADY:
                return False
    cards = [c for c in ((analysis or {}).get("decryption_v5_data") or [])
             if isinstance(c, Mapping) and c.get("is_user_move")
             and _same_position(c.get("fen_before"), row.get("fen_before"))]
    if cards:
        return not any(is_fault_grade(c.get(k)) for c in cards for k in _CARD_GRADES)
    return not any(_review_calls_it_a_fault(m, row) for m in graded)


async def checked_strength_note(db, kind: str,
                                row: Mapping[str, Any]) -> Dict[str, Any]:
    """`build_strength_note`, said only when the engine agrees. The one door
    every page's praise goes through."""
    from services.caption_pipeline import build_strength_note

    if not await engine_agrees_it_was_good(db, row):
        return {"text": "", "verified": False,
                "violations": [{"check": "engine_disagrees", "detail": str(kind)}]}
    return build_strength_note(kind, row)


async def recent_strengths(db, user_id: str, limit: int = 2) -> List[Dict[str, Any]]:
    """Concrete good decisions, newest first, one per kind at most.

    Each carries the move and the game it happened in, so the appreciation
    can be checked by the student against their own memory. Returns [] when
    there is nothing to point at -- silence beats vague praise.
    """
    out: List[Dict[str, Any]] = []
    try:
        file = await db.player_coach_files.find_one({"user_id": user_id}, {"_id": 0, "behaviour_axes": 1}) or {}
    except Exception:                                          # noqa: BLE001
        file = {}
    axes = file.get("behaviour_axes") or {}
    from services.coaching_relationship import _found_by_engine
    for kind, selector in STRENGTH_KINDS:
        if len(out) >= limit:
            break
        try:
            rows = await db.move_observations.find(
                {"user_id": user_id, "fen_before": {"$type": "string"},
                 **selector},
                STRENGTH_PROJECTION).sort("derived_at", -1).to_list(
                    length=STRENGTH_CANDIDATES)
        except Exception as exc:
            logger.warning("recent_strengths: read failed (%s)", str(exc)[:120])
            return out
        row = note = None
        for candidate in rows:
            if kind == "responded_to_threat" and (candidate.get("ignored_opponent_threat") is True
                                                  or not _found_by_engine(candidate)):
                # "Answered" can be a 468 cp blunder that only moved the attacked piece
                # (memory project_handled_chance_is_not_progress): a real answer is also good.
                continue
            note = await checked_strength_note(db, kind, candidate)
            if note.get("verified"):
                row = candidate
                break
        if row is None:
            continue
        out.append({
            "kind": kind,
            "habit": strength_is_a_habit(kind, axes),
            "text": note["text"],
            "move_san": row.get("move_san"),
            "source": {"game_id": row.get("game_id"),
                       "move_number": row.get("move_number")},
        })
    return out


# ---------------------------------------------------------------------------
# learning from what happened (directive section 4)
# ---------------------------------------------------------------------------
# Storing the attempt is not learning from it. These read the attempts back
# and change what the coach does next: which position it offers, whether it
# offers help before the student moves, and what it says when it opens.
#
# Deliberately NOT a model and NOT a score. It is the handful of facts a
# coach carries in their head between sessions: did they get the last one,
# how have the recent ones gone, and is this one worth a nudge.
HINT_AFTER_CONSECUTIVE_MISSES = 2
HISTORY_WINDOW = 10


async def practice_history(db, user_id: str,
                           objective_key: Optional[str] = None
                           ) -> Dict[str, Any]:
    """What has happened on this objective's practice, most recent first."""
    query: Dict[str, Any] = {"user_id": user_id,
                             "schema_version": SCHEMA_VERSION}
    if objective_key:
        query["objective_key"] = objective_key
    try:
        rows = await db.training_solve_attempts.find(
            query, {"_id": 0, "verdict": 1, "attempted_at": 1, "position_id": 1,
                    "objective_key": 1, "assistance": 1, "user_move": 1}
        ).to_list(length=200)
    except Exception as exc:
        logger.warning("practice_history: read failed (%s)", str(exc)[:120])
        rows = []
    rows.sort(key=lambda r: (_as_datetime(r.get("attempted_at"))
                             or _as_datetime("1970-01-01T00:00:00+00:00")),
              reverse=True)
    window = rows[:HISTORY_WINDOW]
    met = sum(1 for r in window if r.get("verdict") == "met")
    missed = sum(1 for r in window if r.get("verdict") == "not_met")
    # Finding it after being shown where to look is progress, but it is not
    # the same evidence as finding it alone, and the coach must not read it
    # as the same. Kept apart here so every decision downstream can choose.
    met_unaided = sum(1 for r in window if r.get("verdict") == "met"
                      and r.get("assistance") != ASSIST_HINT)
    met_assisted = met - met_unaided
    last_was_assisted = bool(window and window[0].get("verdict") == "met"
                             and window[0].get("assistance") == ASSIST_HINT)
    streak_missed = 0
    for r in window:
        if r.get("verdict") == "not_met":
            streak_missed += 1
        elif r.get("verdict") == "met":
            break
    return {
        "attempts": len(rows),
        "recent": window,
        "met": met,
        "met_unaided": met_unaided,
        "met_assisted": met_assisted,
        "last_was_assisted": last_was_assisted,
        "missed": missed,
        # Good chess that was not this objective. Counted apart from both met
        # and missed on purpose: adding it to `met` would claim the concept
        # landed, and adding it to `missed` would call a good move a failure.
        "sound_alternatives": sum(1 for r in window
                                  if r.get("verdict") == "sound_alternative"),
        "last_verdict": window[0].get("verdict") if window else None,
        "last_position_id": window[0].get("position_id") if window else None,
        "consecutive_missed": streak_missed,
        "objective_key": objective_key,
    }


def coaching_carry(history: Mapping[str, Any]) -> Dict[str, Any]:
    """What the coach does differently because of what happened last time.

    Three decisions, all driven by the stored attempts:
      opening_line  what it says before the student moves
      offer_hint    whether it volunteers help this time
      tone          so the surface can show appreciation rather than warning

    The opening line names no squares and no moves, so it carries no chess
    claim and needs no board verification -- it is about the sessions, not
    about a position.
    """
    attempts = int(history.get("attempts") or 0)
    last = history.get("last_verdict")
    missed_run = int(history.get("consecutive_missed") or 0)
    met = int(history.get("met") or 0)
    met_unaided = int(history.get("met_unaided") or 0)
    last_assisted = bool(history.get("last_was_assisted"))
    missed = int(history.get("missed") or 0)

    if attempts == 0:
        return {"opening_line": "", "offer_hint": False, "tone": "neutral",
                "reason": "no_attempts_yet"}

    if missed_run >= HINT_AFTER_CONSECUTIVE_MISSES:
        return {
            "opening_line": ("This one has caught you a couple of times now, "
                             "so I'll give you a nudge before you move."),
            "offer_hint": True, "tone": "support",
            "reason": "consecutive_misses",
        }
    if last == "not_met":
        return {
            "opening_line": ("Last time a position like this caught you. Take "
                             "your time with this one."),
            "offer_hint": False, "tone": "support", "reason": "last_missed",
        }
    # Good chess, and the objective still has not been shown. Both halves of
    # that belong in the opening line: praise alone would imply the concept
    # landed, and "it caught you" would be false about a good move.
    if last == "sound_alternative":
        return {
            "opening_line": ("Last time you found a good move, just not the "
                             "one I was watching for. Let's look for that one "
                             "today."),
            "offer_hint": False, "tone": "encouragement",
            "reason": "last_was_a_sound_alternative",
        }
    # A success that followed a nudge does not yet show the student can find
    # this alone, so it neither earns harder ground nor the same praise. The
    # coach says what actually happened and gives them the unaided try.
    if last == "met" and last_assisted:
        return {
            "opening_line": ("You found the last one once I pointed at the "
                             "square. Let's see this one without the nudge."),
            "offer_hint": False, "tone": "encouragement",
            "reason": "last_met_with_help",
        }
    if last == "met" and met_unaided >= 2 and missed == 0:
        return {
            "opening_line": ("You have found these on your own the last couple "
                             "of times. Let's see a harder one."),
            "offer_hint": False, "tone": "appreciation",
            "reason": "run_of_unaided_successes",
        }
    if last == "met":
        return {
            "opening_line": "You found the last one. Let's keep it going.",
            "offer_hint": False, "tone": "appreciation", "reason": "last_met",
        }
    return {"opening_line": "", "offer_hint": False, "tone": "neutral",
            "reason": "no_clear_signal"}


def practice_hint(situation: Mapping[str, Any]) -> str:
    """A nudge that narrows the search without giving the move away.

    Names a square or a piece, never the move, so the student still has to
    find it. Built from the same facts the position was selected on.
    """
    topic = situation.get("topic_key")
    if topic == "piece_safety":
        return ("Look at the piece you are about to move, and at every square "
                "it could land on. One of them can be taken.")
    if topic == "missed_tactic":
        targets = situation.get("target_moves") or []
        square = str(targets[0])[2:4] if targets and len(str(targets[0])) >= 4 else ""
        if square:
            return f"Something is available on {square}. Work out what gets there."
        # Was "There is material to be won here", which is the same unsupported
        # material claim in a nudge. With no square to point at, the honest
        # nudge is where to look.
        return "Check every capture before anything else."
    if topic == "opponent_threats":
        # The square comes from the same prover the grading uses, so the nudge
        # points where the verdict will be decided. It names no move, and it
        # does not say WHAT is in danger there -- working that out is the
        # exercise.
        threat = _nameable_threat(situation.get("fen"))
        square = (threat or {}).get("threat_square")
        if square:
            return (f"Start with {square}. Work out what they are going to do "
                    f"there, then find the move that stops it.")
        return ("Ask what their last move made possible, and check every "
                "capture and check they now have.")
    return ""
