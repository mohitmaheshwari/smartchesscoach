"""An item a shortcut actor can answer did not require visualization.

These actors generalise three leaks found by hand on real games: a
material total countable from the move list, a bank whose every answer
was "empty", and squares answered by the castling rule. Each actor is
given strictly less than the player, so a correct answer from a
deterministic actor is proof of a shortcut rather than luck.

The three historical leaks are kept here as regression fixtures: if a
generator change reopens one, the matching actor starts winning again.
"""
from __future__ import annotations

import os
import sys

import chess
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.micro_assessment import AssessmentItem, ItemForm    # noqa: E402
from services.micro_assessment_items import (                     # noqa: E402
    build_visualization_item,
)
from services.visualization_shortcut_actors import (              # noqa: E402
    ACTORS, MAX_MODAL_SHARE, ChessRuleOnly, Constant, FinalMoveOnly,
    NotationOnly, PriorExposure, UnchangedStartBoard, WordingPattern,
    bank_health, item_is_sound, normalise, reject_shortcuttable,
    validate_item,
)

OPEN = "r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 4 3"


def _raw(prompt, answer, fen=OPEN, **kw):
    """An item with an arbitrary prompt, for probing one actor."""
    fields = dict(
        item_id="x", purpose="probe", canonical_ids=("CG-15-12",),
        form=ItemForm.CHOICE, fen=fen, answers=(answer,),
        verified_by="fixture", denominator_unit="one task",
        limitations="fixture", prompt=prompt)
    fields.update(kw)
    return AssessmentItem(**fields)


# ----------------------------------------- leak 1: countable from notation
def test_the_notation_actor_beats_a_total_material_question():
    """The exact question the first generator asked.

    32 minus the number of `x` characters, no board needed.
    """
    start = chess.Board(OPEN)
    pawns = len(start.pieces(chess.PAWN, chess.WHITE))
    item = _raw("From the position shown, play these moves in your head: "
                "Nxe5 Nxe5. How many pawns does White then have?",
                str(pawns - 2))
    got = NotationOnly().run(item, ())
    assert got.succeeded, (
        "the notation actor should beat a count the move list gives away")


def test_the_notation_actor_fails_when_the_capture_was_a_different_piece():
    """`Nxe5` does not say WHAT was taken, so a per-type count is sound."""
    start = chess.Board(OPEN)
    pawns = len(start.pieces(chess.PAWN, chess.WHITE))
    # A knight came off, so White's pawn count is unchanged.
    item = _raw("From the position shown, play these moves in your head: "
                "Nxe5 Nxe5. How many pawns does White then have?",
                str(pawns))
    assert not NotationOnly().run(item, ()).succeeded


# ------------------------------------------- leak 2: the unchanged board
def test_the_unchanged_board_actor_beats_an_item_whose_answer_never_changed():
    """Mode A keeps that board in front of the player."""
    board = chess.Board(OPEN)
    # f3 holds a white knight before the line and the item claims so.
    item = _raw("From the position shown, play these moves in your head "
                "without moving the pieces: Bb5 a6. What is then standing "
                "on f3? ", "white knight")
    assert UnchangedStartBoard().run(item, ()).succeeded


def test_the_unchanged_board_actor_fails_on_a_square_the_line_changed():
    it = build_visualization_item(
        OPEN, ["Bb5", "a6", "Bxc6", "dxc6"], item_id="t")
    assert it is not None
    assert not UnchangedStartBoard().run(it, ()).succeeded


# ------------------------------------------- leak 3: the castling rule
def test_the_rule_actor_beats_asking_what_castling_puts_on_f1():
    item = _raw("From the position shown, play these moves in your head "
                "without moving the pieces: O-O Bc5. What is then standing "
                "on f1? ", "white rook")
    assert ChessRuleOnly().run(item, ()).succeeded


def test_the_generator_no_longer_produces_a_castling_square_item():
    """The guard that closed leak 3, checked through the generator."""
    board = chess.Board(
        "r1bqk2r/pppp1ppp/2n2n2/2b1p3/2B1P3/2NP1N2/PPP2PPP/R1BQK2R w KQkq - 0 6")
    it = build_visualization_item(board.fen(), ["O-O", "O-O", "Bg5", "h6"],
                                  item_id="t")
    if it is None:
        return
    assert not ChessRuleOnly().run(it, ()).succeeded


# ----------------------------------------------- the final-move shortcut
def test_the_final_move_actor_beats_asking_where_the_last_piece_landed():
    item = _raw("From the position shown, play these moves in your head "
                "without moving the pieces: Bb5 a6 Bxc6. What is then "
                "standing on c6? ", "white bishop")
    assert FinalMoveOnly().run(item, ()).succeeded


def test_the_generator_never_asks_about_the_final_destination():
    it = build_visualization_item(
        OPEN, ["Bb5", "a6", "Bxc6", "dxc6"], item_id="t")
    assert it is not None
    assert not FinalMoveOnly().run(it, ()).succeeded


# --------------------------------------------------- wording and exposure
def test_the_wording_actor_beats_a_prompt_that_names_its_own_answer():
    item = _raw("Play these moves in your head: e5 Nf3. Is the square "
                "empty afterwards? ", "empty")
    assert WordingPattern().run(item, ()).succeeded


def test_a_previously_seen_item_is_beaten_by_the_exposure_actor():
    it = build_visualization_item(OPEN, ["Bb5", "a6", "Bxc6", "dxc6"],
                                  item_id="t", previously_reviewed=True)
    assert it is not None
    assert PriorExposure().run(it, ()).succeeded
    assert not item_is_sound(it), (
        "an item from a reviewed game must not pass as independent evidence")


def test_a_novel_item_is_not_beaten_by_the_exposure_actor():
    it = build_visualization_item(OPEN, ["Bb5", "a6", "Bxc6", "dxc6"],
                                  item_id="t", previously_reviewed=False)
    assert it is not None
    assert not PriorExposure().run(it, ()).succeeded


# ------------------------------------ Constant is NOT a per-item verdict
def test_the_constant_actor_is_not_used_to_reject_items():
    """It would delete valid chess whose answer is merely popular.

    On the first real run it beat 64 of 379 sound items, every one of
    them good content. A modal answer is a property of the BANK.
    """
    assert not any(isinstance(a, Constant) for a in ACTORS)


def test_a_popular_answer_alone_does_not_reject_an_item():
    items = [build_visualization_item(OPEN, ["Bb5", "a6", "Bxc6", "dxc6"],
                                      item_id="t%d" % n) for n in range(4)]
    items = [i for i in items if i is not None]
    assert items
    kept, why = reject_shortcuttable(items)
    assert len(kept) == len(items), why
    assert "constant" not in why


def test_bank_health_reports_a_guessable_bank_without_deleting_from_it():
    class Fake:
        def __init__(self, a):
            self.answers = (a,)
            self.prompt = ""
            self.fen = OPEN
            self.item_id = "f"

    degenerate = [Fake("empty") for _ in range(10)]
    h = bank_health(degenerate)
    assert h.modal_answer == "empty"
    assert h.modal_share == 1.0
    assert h.guessable
    assert h.constant_actor_beats == 10

    varied = [Fake(a) for a in ("empty", "white rook", "black pawn",
                                "white queen", "black knight", "white king")]
    h2 = bank_health(varied)
    assert not h2.guessable
    assert h2.distinct_answers == 6
    assert h2.modal_share <= MAX_MODAL_SHARE + 1e-9


def test_bank_health_on_nothing_is_not_a_crash():
    h = bank_health([])
    assert h.size == 0 and h.modal_answer is None and not h.guessable


# ------------------------------------------------------------- housekeeping
def test_normalise_makes_comparison_insensitive_to_case_and_space():
    assert normalise("  White  Rook ") == "white rook"
    assert normalise(None) == ""


def test_generator_items_defeat_every_per_item_actor():
    """The property that matters, checked through the real generator."""
    for moves in (["Bb5", "a6", "Bxc6", "dxc6"],
                  ["Nxe5", "Nxe5", "d4", "Bd6"],
                  ["d4", "exd4", "Nxd4", "Nf6"]):
        it = build_visualization_item(OPEN, moves, item_id="t")
        if it is None:
            continue
        beaten = validate_item(it)
        assert not beaten, (
            "%s beaten by %s" % (it.prompt,
                                 [b.actor for b in beaten]))
