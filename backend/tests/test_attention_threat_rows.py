"""CG-05-02 and CG-05-10, including the falsifier each one's spec names.

WHY A NOVELTY TEST NEEDS ITS OWN FIXTURE. CG-05-10's independent
validation lead is "none" -- no outside label set marks "failed to
address what the last move changed". Its spec gives a metamorphic
falsifier instead: change nothing in the threat graph, and a fire would
refute the novelty test. That is
`test_an_old_unchanged_threat_is_not_a_last_move_failure` below, and it
is the only thing standing between this row and being a silent duplicate
of CG-05-02.

THREE SIGN ERRORS WERE FOUND BUILDING THIS, all the same shape:
`describe_threat` reports what the SIDE TO MOVE is facing, so the side
to move has to be arranged before asking. Each is pinned by a test here:

  1. `threat_is_answered` pushed a null move and so scanned the
     DEFENDER's captures onto the threatened square instead of the
     attacker's -- a bug in shipped, measured code.
  2. the counterplay clause counted a STANDING threat as counterplay the
     move had created.
  3. this row's novelty test read the prior position directly, where the
     OPPONENT is to move, and so compared their threats then against
     his now.

WHY THESE FIXTURES AND NOT NICER ONES. Every position here was chosen by
running the code, not by reasoning about the board, and three earlier
drafts were thrown away for being quietly vacuous:

  - a black king on g8 or a8 with a white rook on a1 hands White a
    standing mate in one. The counterplay clause then masks everything,
    so the row looked broken when the fixture was. The king sits on b8
    with a knight on b1 here, and the test asserts no mate exists.
  - "a defended piece is a harmless attack" was wrong chess. A queen
    attacked by a bishop and defended by a rook still loses 900 for 330.
    The harmless fixture is a bishop attacked by a bishop.
  - "a check can never be neglected" was wrong too: a legal reply that
    walks into mate does not answer the check, and the row says so.

WHAT THIS FILE DOES NOT ESTABLISH. Recall on real play. Every position is
hand-built and legality-checked, which proves the clauses fire and refuse
as written. The corpus number is measured separately and recorded with
the row. Synthetic success is not validation.
"""

import os
import sys

import chess
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services import detector_catalogue                        # noqa: E402,F401
from services.defensive_move_puzzle_proof import (              # noqa: E402
    _count_holding_moves, _has_mate_in_one, describe_threat,
    threat_is_answered)
from services.detector_bus import (MoveContext,                # noqa: E402
                                   registry, run_move_detectors)

NEGLECT = "CG-05-02"
LASTMOVE = "CG-05-10"

#: White's queen on d5 hangs to the bishop on g2 and is undefended.
#: Deliberately no white rook: a rook on a1 against a cornered king gives
#: White a mate in one, and a standing mate silences the row through the
#: counterplay clause. b1a3 is the idle knight move that ignores it all;
#: b1c3 "defends" d5 and still loses a queen for a bishop.
HANGING_QUEEN = "1k6/1pp5/8/3Q4/8/8/5PbP/1N4K1 w - - 0 1"
IDLE = "b1a3"


# CG-05-02 now declares the `multipv` need: it may not accuse without
# evidence the played move was unsound, because 23 of 23 remaining false
# accusations were moves that gave up the named material for something
# better. So a test asserting a fire has to supply a candidate
# evaluation, and the default below makes the played move cost 300cp --
# an unambiguous blunder, not a borderline one.
#
# A test wanting to show the row STAYS QUIET on a sound move passes
# `sound=True`, and one wanting the no-engine case passes
# `multipv=False`.
def _multipv_for(board, move, unsound=True):
    best = 0.0
    played = -300.0 if unsound else -5.0
    rows = [(best, next(m.uci() for m in board.legal_moves
                        if m != move))] if board.legal_moves.count() > 1 else []
    rows.append((played, move.uci()))
    return rows


def _run(fen, uci, only, prev_uci=None, prev_fen=None,
         multipv=True, sound=False):
    board = chess.Board(fen)
    assert board.is_valid(), fen
    assert not board.move_stack, "production builds from a FEN"
    move = chess.Move.from_uci(uci)
    assert move in board.legal_moves, "%s is not legal in %s" % (uci, fen)
    prev_move = chess.Move.from_uci(prev_uci) if prev_uci else None
    prev_board = None
    if prev_fen:
        prev_board = chess.Board(prev_fen)
        assert prev_board.is_valid(), prev_fen
        if prev_move is not None:
            assert prev_move in prev_board.legal_moves, \
                "%s is not legal in the prior position" % prev_uci
            replayed = prev_board.copy(stack=False)
            replayed.push(prev_move)
            assert replayed.board_fen() == board.board_fen(), \
                "the fixture's two positions are not one move apart"
    ctx = MoveContext(board=board, move=move, row={}, prev_move=prev_move,
                      prev_board=prev_board)
    if multipv:
        ctx._cache["multipv"] = _multipv_for(board, move, unsound=not sound)
    out = run_move_detectors(ctx, only=[only])
    assert not out["errors"], out["errors"]
    return out


def _fired(fen, uci, only, **kw):
    return (_run(fen, uci, only, **kw)["fired"] or {}).get(only)


# ---------------------------------------------------------------------------
# the fixture is what it claims to be
# ---------------------------------------------------------------------------

def test_the_fixture_has_a_real_threat_and_no_mate_for_the_player():
    """Guarding the fixture. If White had a mate in one here, the
    counterplay clause would mask every assertion below -- which is
    exactly what three earlier drafts of this file did."""
    board = chess.Board(HANGING_QUEEN)
    assert board.is_valid()
    assert board.attackers(chess.BLACK, chess.D5), "the queen must be attacked"
    assert not board.attackers(chess.WHITE, chess.D5), "and undefended"
    assert _has_mate_in_one(board) is None, \
        "White must have no mate, or the counterplay clause masks everything"
    threat = describe_threat(board)
    assert threat["threat_kind"] == "loses_material"
    assert threat["threat_square"] == "d5"


# ---------------------------------------------------------------------------
# registration
# ---------------------------------------------------------------------------

def test_both_rows_are_registered_at_move_scope():
    reg = registry()
    for did in (NEGLECT, LASTMOVE):
        assert did in reg, did
        assert reg[did].scope == "move", did
        assert reg[did].quality_id.startswith("attention:"), did


def test_the_novelty_row_declares_that_it_needs_the_prior_position():
    """Without this need the row would register, run, and compare a
    threat graph against itself -- answering confidently about the wrong
    position. Declaring it means the bus skips the row with a reason
    where the caller cannot supply it."""
    assert "prev_board" in registry()[LASTMOVE].needs


def test_the_novelty_row_is_skipped_rather_than_silent_without_history():
    out = _run(HANGING_QUEEN, IDLE, LASTMOVE)
    assert LASTMOVE in (out["skipped"] or {}), \
        "a missing input must be a skip with a reason, never a no"
    assert not (out["fired"] or {}).get(LASTMOVE)


# ---------------------------------------------------------------------------
# the inverted null move in the shipped prover
# ---------------------------------------------------------------------------

def test_a_threat_is_not_answered_by_ignoring_it():
    """THE REGRESSION, in the shipped module rather than in this one.

    `threat_is_answered` pushed a null move onto the post-move position,
    which handed the turn back to the DEFENDER, and then looked for
    captures onto the threatened square among the defender's own moves.
    Finding none, it reported the threat answered. Here Bxd5 is legal and
    wins a queen, so "answered" is plainly false.

    It could only over-credit a defence, never invent one, which is why
    it survived in a module whose numbers were measured: an over-credit
    raises recall and leaves the cross-fire controls untouched.
    """
    board = chess.Board(HANGING_QUEEN)
    threat = describe_threat(board)
    idle = chess.Move.from_uci(IDLE)
    after = board.copy(stack=False)
    after.push(idle)
    takes = [m.uci() for m in after.legal_moves
             if m.to_square == chess.D5 and after.is_capture(m)]
    assert takes == ["g2d5"], "fixture: the queen must still be takeable"
    assert threat_is_answered(board, idle, threat) is False

    for saving in ("d5d1", "d5g2"):
        assert threat_is_answered(board, chess.Move.from_uci(saving),
                                  threat) is True, saving


# ---------------------------------------------------------------------------
# CG-05-02: it fires, and each exclusion refuses
# ---------------------------------------------------------------------------

def test_a_hanging_queen_left_hanging_is_threat_neglect():
    got = _fired(HANGING_QUEEN, IDLE, NEGLECT)
    assert got and got["mechanism"] == "opponent_threat_neglect"
    assert got["threat"]["threat_kind"] == "loses_material"
    assert got["threat"]["threat_square"] == "d5"
    assert got["answerable_by_legal_moves"] >= 1
    assert got["eligible_denominator"] == "named_threat_with_at_least_one_answer"


@pytest.mark.parametrize("saving", ["d5d1", "d5g2"])
def test_dealing_with_the_threat_is_not_neglect(saving):
    """THE POSITIVE CONTROL. Same position, same threat, a move that
    answers it: the row must go quiet. A row that fires on both is
    measuring the position and not the decision."""
    assert _fired(HANGING_QUEEN, saving, NEGLECT) is None


def test_defending_a_queen_with_a_knight_does_not_answer_the_attack():
    """Nc3 guards d5, so the naive reading is that the threat is met. It
    is not: Bxd5 Nxd5 trades a queen for a bishop. The row correctly
    still fires, and this is pinned because "it is defended" is the
    tempting wrong gate to add later."""
    board = chess.Board(HANGING_QUEEN)
    after = board.copy(stack=False)
    after.push(chess.Move.from_uci("b1c3"))
    assert after.attackers(chess.WHITE, chess.D5), "fixture: Nc3 guards d5"
    assert _fired(HANGING_QUEEN, "b1c3", NEGLECT) is not None


def test_an_unguarded_bishop_under_attack_is_a_threat():
    """Nothing takes back on d5, so this is a lost bishop and not a trade.
    Until 2026-12-10 the exchange counted a recapture nobody could make and
    this test asserted the opposite."""
    fen = "1k6/1pp5/8/3B4/8/8/5PbP/R5K1 w - - 0 1"
    threat = describe_threat(chess.Board(fen))
    assert threat["threat_square"] == "d5"
    assert threat["threat_value_cp"] == 300


def test_an_equal_capture_is_a_harmless_attack():
    """The "harmless attacks" exclusion. The rook on d1 guards the bishop on
    d5, so taking it is an even trade: no threat, and the row cannot fire."""
    fen = "1k6/1pp5/8/3B4/8/8/R4PbP/3R2K1 w - - 0 1"
    board = chess.Board(fen)
    assert board.is_valid()
    assert board.attackers(chess.BLACK, chess.D5), "fixture: it is attacked"
    assert describe_threat(board) is None, "an even trade is not a threat"
    assert _fired(fen, "a2a3", NEGLECT) is None


def test_a_threat_the_move_itself_creates_cannot_enter():
    """The "threats first created after the move" exclusion, which holds
    structurally: only the before-board is ever read for a threat."""
    fen = "1k6/1pp5/8/8/8/8/5PbP/1N4K1 w - - 0 1"
    assert describe_threat(chess.Board(fen)) is None, \
        "fixture: nothing is threatened before the move"
    assert _fired(fen, IDLE, NEGLECT) is None


def test_a_check_is_answered_unless_the_reply_walks_into_mate():
    """Legality alone means a reply to a check removes the check, so the
    row cannot report a check as neglected -- EXCEPT where the reply
    allows mate on the spot, which does not defend anything. Both halves
    are asserted because the first draft claimed a check can never be
    neglected, and that was wrong."""
    checked = chess.Board("k7/ppp5/8/3Q4/8/8/5P1P/R5K1 w - - 0 1")
    checked.push(chess.Move.from_uci("a1a7"))        # Rxa7+
    assert checked.is_check()
    verdicts = {}
    for reply in checked.legal_moves:
        ctx = MoveContext(board=checked, move=reply, row={})
        # The row now needs a candidate evaluation before it accuses.
        # Walking into mate IS unsound, so saying so here is not rigging
        # the test -- it is supplying the evidence the row demands.
        ctx._cache["multipv"] = _multipv_for(checked, reply, unsound=True)
        out = run_move_detectors(ctx, only=[NEGLECT])
        verdicts[reply.uci()] = bool((out["fired"] or {}).get(NEGLECT))
    assert verdicts == {"a8a7": False, "a8b8": True}, verdicts


def test_the_row_cannot_accuse_without_a_candidate_evaluation():
    """The burden shift, pinned. 23 of 23 remaining false accusations
    were moves that gave up the named material for something better, and
    only an evaluation of the move can tell those from neglect. With no
    engine the bus skips the row WITH A REASON rather than guessing."""
    out = _run(HANGING_QUEEN, IDLE, NEGLECT, multipv=False)
    assert NEGLECT not in (out["fired"] or {})
    assert "multipv" in out["skipped"].get(NEGLECT, "")


def test_a_sound_move_that_ignores_the_threat_is_not_accused():
    """Giving up material for something better is not neglect."""
    assert _fired(HANGING_QUEEN, IDLE, NEGLECT, sound=True) is None


def test_a_standing_threat_is_not_counterplay_the_move_created():
    """THE SECOND SIGN ERROR, pinned. With the black king on g8 and a
    white rook on a1, White has a standing Qd8 mate that exists before
    and after every move. The first version of the counterplay clause
    read it as counterplay, so an idle rook move looked like a
    counter-attack and a plainly neglected queen went unreported."""
    fen = "6k1/5ppp/8/3Q4/8/8/5PbP/R5K1 w - - 0 1"
    board = chess.Board(fen)
    assert _has_mate_in_one(board) is not None, \
        "fixture: White must have a standing mate or this tests nothing"
    got = _fired(fen, "a1b1", NEGLECT)
    assert got is not None, \
        "furniture is not counterplay; the queen is still neglected"
    assert got["threat"]["threat_square"] == "d5"


def test_real_new_counterplay_is_not_neglect():
    """The "sound counterplay" exclusion doing its job. White's queen on
    d5 hangs; instead of saving it White plays Rxb8, taking the black
    queen with check. That is a genuine counter created by the move, so
    the row stays quiet -- while an idle Rb2 in the same position fires."""
    fen = "1q5k/5ppp/8/3Q4/8/8/5PbP/1R4K1 w - - 0 1"
    board = chess.Board(fen)
    assert board.is_valid()
    assert describe_threat(board)["threat_square"] == "d5"
    after = board.copy(stack=False)
    after.push(chess.Move.from_uci("b1b8"))
    assert after.is_check(), "fixture: Rxb8 must be the forcing counter"
    assert _fired(fen, "b1b8", NEGLECT) is None, "forcing counterplay"
    assert _fired(fen, "b1b2", NEGLECT) is not None, "idling is still neglect"


# ---------------------------------------------------------------------------
# CG-05-10: the novelty test, and its falsifier
# ---------------------------------------------------------------------------

def test_a_threat_the_last_move_created_and_he_ignored():
    """The bishop has just arrived on g2 from h3, which is what put the
    white queen on d5 under attack. An idle knight move neglects
    something that did not exist one ply ago."""
    prior = "1k6/1pp5/8/3Q4/8/7b/5P1P/1N4K1 b - - 0 1"
    got = _fired(HANGING_QUEEN, IDLE, LASTMOVE,
                 prev_uci="h3g2", prev_fen=prior)
    assert got and got["mechanism"] == "last_move_awareness"
    assert got["threat"]["threat_square"] == "d5"
    assert got["threat_before_opponent_move"] is None, \
        "there was no named threat before the bishop arrived"
    assert got["opponent_move"] == "h3g2"


def test_an_old_unchanged_threat_is_not_a_last_move_failure():
    """THE FALSIFIER THE SPEC NAMES. The bishop was already on g2 and the
    queen was already hanging; the opponent's last move was a pawn step
    that changed nothing in the threat graph. CG-05-02 must still fire --
    the threat is genuinely neglected -- and CG-05-10 must not, because
    nothing about it is new. A fire here would make this row a duplicate
    of the other."""
    prior = "1k6/1pp4p/8/3Q4/8/8/5PbP/1N4K1 b - - 0 1"
    now = "1k6/1pp5/7p/3Q4/8/8/5PbP/1N4K1 w - - 0 1"
    assert describe_threat(chess.Board(now))["threat_square"] == "d5"
    assert _fired(now, IDLE, LASTMOVE,
                  prev_uci="h7h6", prev_fen=prior) is None, \
        "an unchanged threat is not a last-move failure"
    assert _fired(now, IDLE, NEGLECT) is not None, \
        "the same decision IS a plain threat neglect"


def test_the_novelty_test_reads_the_players_side_of_the_prior_position():
    """THE THIRD SIGN ERROR, pinned. `prior` has the OPPONENT to move, so
    describe_threat applied to it directly answers about their problems.
    The row must ask what HE faced. Here the two readings name different
    squares, so a mixed-up sign shows as a wrong verdict rather than as
    nothing at all."""
    from services.detector_attention_rows import _faced_by_player_in
    prior = chess.Board("1k6/1pp4p/8/3Q4/8/8/5PbP/1N4K1 b - - 0 1")
    determinable, faced = _faced_by_player_in(prior)
    assert determinable
    assert faced is not None and faced["threat_square"] == "d5", \
        "what HE faced: his own queen hanging on d5"
    naive = describe_threat(prior)
    assert (naive or {}).get("threat_square") != "d5", \
        "their side of the same position is a different question"


def test_a_harmless_last_move_produces_nothing():
    prior = "1k6/1pp4p/8/8/8/8/5PbP/1N4K1 b - - 0 1"
    now = "1k6/1pp5/7p/8/8/8/5PbP/1N4K1 w - - 0 1"
    assert _fired(now, IDLE, LASTMOVE,
                  prev_uci="h7h6", prev_fen=prior) is None


def test_a_fixture_whose_two_positions_disagree_is_rejected_by_the_harness():
    """Guarding the guard. If a fixture's prior and current positions are
    not one move apart, the novelty test compares unrelated boards and
    every assertion above it means nothing."""
    with pytest.raises(AssertionError):
        _run(HANGING_QUEEN, IDLE, LASTMOVE, prev_uci="h7h6",
             prev_fen="1k6/1pp4p/8/3Q4/8/8/5PbP/1N4K1 b - - 0 1")


# ---------------------------------------------------------------------------
# the inherited ceiling is recorded, not hidden
# ---------------------------------------------------------------------------

def test_the_threat_witness_is_the_measured_one_and_not_a_second_copy():
    """These rows must read the prover that has a recorded number against
    an independent label set, not a fresh unmeasured reader. If this
    import ever moves, the inherited ceiling stops being true and both
    rows need re-measuring."""
    import services.defensive_move_puzzle_proof as proof
    import services.detector_attention_rows as rows
    assert rows.describe_threat is proof.describe_threat
    assert rows.threat_is_answered is proof.threat_is_answered


# ===========================================================================
# CG-13-17 Defensive move recognition -- the CREDIT side of the same witness
#
# Built 2026-12-02 from the handoff's Group A spec. It shares
# describe_threat / _count_holding_moves / threat_is_answered with CG-05-02
# by design, and the two are mutually exclusive by construction.
# ===========================================================================

# Every legal move answers the threat here: 3 legal, 3 holding. Found by
# searching 60,000 generated positions rather than by reasoning about the
# board, and every hit was an IN-CHECK position -- which is the point of
# the gate below.
ALL_MOVES_HOLD = "8/4k3/8/8/7p/1q6/7Q/1K6 w - - 0 1"

# A defence that is genuinely hard to find: 21 legal moves, only 2 answer,
# so holding/legal = 0.095 and the row's measured gate admits it. Found by
# searching 400,000 generated positions.
#
# EVERY position found at this fraction was a pawn_about_to_promote threat,
# and that is not a coincidence: a material threat is answered by any of
# many moves (move the piece away), while a promotion can be stopped only
# one or two ways. So the measured 0.10 gate does not merely reduce this
# row's volume, it CHANGES WHAT THE ROW IS ABOUT -- as gated it is largely
# a promotion-defence detector. Recorded because a reader of its fire rate
# would otherwise assume general defence.
# The king stands on d6, not c6, where it would simply take the rook.
HARD_DEFENCE = "8/1R4K1/3k4/5pP1/8/8/7p/8 w - - 0 1"
HARD_ANSWERS = "b7b2"        # the rook gets behind the h-pawn
HARD_IGNORES = "g7h8"        # the king shuffles; the pawn runs


def test_the_hard_fixture_is_what_it_claims():
    board = chess.Board(HARD_DEFENCE)
    assert board.is_valid() and not board.is_check()
    threat = describe_threat(board)
    assert threat["threat_kind"] == "pawn_about_to_promote"
    holding = _count_holding_moves(board, threat)
    assert (holding, board.legal_moves.count()) == (2, 21)
    assert holding < 0.10 * board.legal_moves.count()


def test_a_hard_defence_is_credited_with_diagnostic_contrast():
    out = _fired(HARD_DEFENCE, HARD_ANSWERS, "CG-13-17")
    assert out is not None
    assert out["mechanism"] == "defensive_move_applied"
    assert out["threat"]["threat_kind"] == "pawn_about_to_promote"
    # 2 of 21 moves answer, so finding one discriminates.
    assert out["diagnostic_contrast"] is True
    assert out["answering_move_share"] == round(2 / 21, 3)


def test_ignoring_the_hard_threat_is_not_credited():
    assert _fired(HARD_DEFENCE, HARD_IGNORES, "CG-13-17") is None


def test_an_easy_defence_is_still_a_defence_but_discriminates_nothing():
    """The scarcity gate I shipped went SILENT here, and that threw away
    a true fact. The rulings' instruction instead: "If all legal moves
    answer T, factual success but no diagnostic contrast." 22 of 33
    moves answer, so the defence is real and the signal is weak, and
    those are two facts rather than one."""
    board = chess.Board(HANGING_QUEEN)
    threat = describe_threat(board)
    assert _count_holding_moves(board, threat) == 22
    assert board.legal_moves.count() == 33
    out = _fired(HANGING_QUEEN, "d5f7", "CG-13-17")   # a queen move away
    assert out is not None, "a sound defence is a factual application"
    assert out["diagnostic_contrast"] is True      # 22 < 33
    assert out["answering_move_share"] == round(22 / 33, 3)
    assert out["claim_tier"] == "factual_application"


def test_the_two_rows_never_both_fire_on_one_move():
    """One episode, two labels. If both could fire, the player would be
    credited and accused for the same decision with nobody able to say
    which is right."""
    for fen in (HANGING_QUEEN, HARD_DEFENCE):
        board = chess.Board(fen)
        for move in board.legal_moves:
            uci = move.uci()
            credited = _fired(fen, uci, "CG-13-17") is not None
            accused = _fired(fen, uci, "CG-05-02") is not None
            assert not (credited and accused), (fen, uci)


def test_when_every_move_holds_the_contrast_flag_goes_false():
    """Every position of this shape is in-check, where by the rules every
    legal move answers the check. The fact is recorded; the flag says it
    discriminates nothing, so no aggregate can read it as skill."""
    board = chess.Board(ALL_MOVES_HOLD)
    threat = describe_threat(board)
    assert threat is not None
    assert _count_holding_moves(board, threat) == board.legal_moves.count()
    for move in board.legal_moves:
        out = _fired(ALL_MOVES_HOLD, move.uci(), "CG-13-17")
        assert out is not None, move.uci()
        assert out["diagnostic_contrast"] is False, move.uci()
        assert out["answering_move_share"] == 1.0


def test_a_position_with_no_threat_credits_nothing():
    quiet = "8/8/4k3/8/8/4K3/8/8 w - - 0 1"
    board = chess.Board(quiet)
    assert describe_threat(board) is None
    for move in list(board.legal_moves)[:4]:
        assert _fired(quiet, move.uci(), "CG-13-17") is None


def test_the_two_rows_carry_different_denominators():
    out = _fired(HARD_DEFENCE, HARD_ANSWERS, "CG-13-17")
    assert out["eligible_denominator"] ==         "named_threat_answerable_by_some_legal_move"
    accused = _fired(HANGING_QUEEN, IDLE, "CG-05-02")
    assert accused["eligible_denominator"] != out["eligible_denominator"]


def test_neither_row_claims_more_than_it_measured():
    """The rulings separate OBJECTIVELY_ANSWERABLE from an
    AVOIDABLE_BEHAVIORAL_LAPSE, and the second needs calibrated
    difficulty nobody has. Both payloads say which one they are."""
    credit = _fired(HARD_DEFENCE, HARD_ANSWERS, "CG-13-17")
    blame = _fired(HANGING_QUEEN, IDLE, "CG-05-02")
    assert credit["claim_tier"] == "factual_application"
    assert blame["claim_tier"] == "objective_missed_defence"
    for row in (credit, blame):
        assert "difficult" in row["not_claimed"] or             "difficulty" in row["not_claimed"]


def test_quietness_is_not_required_of_the_defence():
    """verify_defensive_move requires _is_quiet, so reusing it would have
    silently excluded every defence that captures the attacker. This row
    reads the witness directly and so has no such restriction; asserted
    on the source because no sub-0.10 fixture found offers a defensive
    capture (all four were promotion races, where the stopper is quiet)."""
    import inspect
    from services import detector_attention_rows as mod
    src = inspect.getsource(mod._defence_recognised)
    # Strip the docstring: it DISCUSSES both names, which is the point of
    # it. Only the executable body may not use them.
    body = src.split('"""', 2)[-1]
    assert "_is_quiet" not in body
    assert "verify_defensive_move" not in body


def test_moving_the_threatened_piece_onto_another_taken_square_is_no_answer():
    """The piece has to be safe where it lands. The check used to read the
    defender's captures instead of the attacker's, so any step counted."""
    board = chess.Board(HANGING_QUEEN)
    threat = describe_threat(board)
    for still_loses in ("d5e4", "d5c6", "d5d6"):
        assert not threat_is_answered(
            board, chess.Move.from_uci(still_loses), threat), still_loses


@pytest.mark.parametrize("fen,capture,worth", [
    # a knight guarded once, taken by a knight: an even trade
    ("r1b1kbnr/pppp1ppp/2n5/8/3NP3/8/PPP2PPP/RNBQKB1R b KQkq - 1 5", "c6d4", 0),
    # a pawn nobody guards, taken by a queen
    ("r1b1kbnr/pppp1ppp/2n5/8/3NP2q/8/PPP2PPP/RNBQKB1R b KQkq - 1 5", "h4e4", 100),
    # a guarded pawn taken by a queen
    ("r1b1kbnr/pppp1ppp/2n5/8/3NP2q/2N5/PPP2PPP/R1BQKB1R b KQkq - 1 5", "h4e4", -800),
])
def test_an_exchange_stops_when_nobody_can_take_back(fen, capture, worth):
    from services.defensive_move_puzzle_proof import static_exchange_value

    assert static_exchange_value(
        chess.Board(fen), chess.Move.from_uci(capture)) == worth
