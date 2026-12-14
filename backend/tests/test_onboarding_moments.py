"""The first lesson's positions: every sentence proved, every pick sensible."""

import json
import os
import sys

import chess
import pytest

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from scripts.build_onboarding_moments import (                  # noqa: E402
    BANK, build, explain_best_move, explain_reply, is_proved_fork)
from services.onboarding_moments import (                       # noqa: E402
    MOMENT_ORDER, START_RATING, choose_moment, load_moments)


@pytest.fixture(scope="module")
def rows():
    with open(BANK, encoding="utf-8") as fh:
        return {r["item_id"]: r for r in json.load(fh)["items"]}


def test_the_shipped_file_is_exactly_what_the_prover_produces():
    """Re-proves every sentence. Fails if the bank, the prover or the file
    is edited without the other two."""
    assert load_moments() == build()["items"]


def test_the_lesson_has_every_kind_of_moment():
    kinds = {m["moment"] for m in load_moments().values()}
    assert kinds == set(MOMENT_ORDER)


def test_the_answer_shown_is_one_the_bank_accepts(rows):
    for item_id, m in load_moments().items():
        row = rows[item_id]
        if row["task"] == "concept_discrimination":
            assert (m["move"] != "") == (row["accept"] == ["yes"]), item_id
        else:
            assert m["move"] == row["accept"][0], item_id
        if m["move"]:
            assert chess.Move.from_uci(m["move"]) in chess.Board(row["fen"]).legal_moves


def test_no_sentence_carries_a_number_grade_or_verdict_on_the_student():
    for m in load_moments().values():
        assert not any(w in m["why"].lower() for w in
                       ("centipawn", "blunder", "mistake", "rating", "obvious", "natural"))


def test_a_fork_that_can_be_taken_is_not_called_a_fork():
    move = chess.Move.from_uci("d5c7")       # hits the king and the rook
    assert is_proved_fork(chess.Board("r3k3/8/8/3N4/8/8/8/4K3 w - - 0 1"), move)
    # The same jump, but their queen guards c7.
    assert not is_proved_fork(chess.Board("r2qk3/8/8/3N4/8/8/8/4K3 w - - 0 1"), move)


def test_a_piece_that_can_be_taken_back_is_not_called_won():
    # A rook for a guarded knight is not a win; for a loose one it is.
    move = chess.Move.from_uci("d2d5")
    assert explain_best_move(chess.Board("4k3/8/4p3/3n4/8/8/3R4/4K3 w - - 0 1"), move) is None
    assert "nothing can take it back" in explain_best_move(
        chess.Board("4k3/8/8/3n4/8/8/3R4/4K3 w - - 0 1"), move)


def test_a_mate_is_only_taught_where_it_is_the_only_mate():
    two = chess.Board("k7/8/1K6/8/8/8/8/Q6R w - - 0 1")
    assert explain_best_move(two, chess.Move.from_uci("h1h8")) is None


def test_a_reply_is_only_explained_when_it_is_the_only_one_of_its_kind():
    # Two black pawns can take on d5.
    board = chess.Board("4k3/8/2p1p3/3N4/8/8/8/4K3 b - - 0 1")
    assert explain_reply(board, chess.Move.from_uci("e6d5"),
                         chess.Move.from_uci("c3d5")) is None


M = {"n1": {"moment": "notice", "rating": 700}, "n2": {"moment": "notice", "rating": 1050},
     "m1": {"moment": "move", "rating": 1200}, "r1": {"moment": "reply", "rating": 1300}}


def _done(*verdicts):
    return [{"context": "first_lesson", "verdict": v, "created_at": str(i)}
            for i, v in enumerate(verdicts)]


def test_the_three_moments_come_in_order():
    assert choose_moment(M, [], None, M) == "n2"          # closest to START_RATING
    assert choose_moment(M, _done("correct"), None, M) == "m1"
    assert choose_moment(M, _done("correct", "skipped"), None, M) == "r1"


def test_a_known_rating_moves_the_first_position():
    assert START_RATING == 1000
    assert choose_moment(M, [], 600, M) == "n1"


def test_wrong_answers_make_the_next_ones_easier():
    left = ["n1", "n2"]
    assert choose_moment(left, _done("incorrect", "incorrect", "skipped"), None, M) == "n1"


def test_answers_given_elsewhere_do_not_advance_the_lesson():
    other = [{"verdict": "correct", "created_at": "0"}]
    assert choose_moment(M, other, None, M) == "n2"


def test_it_ends_cleanly():
    assert choose_moment([], [], None, M) is None
    assert choose_moment(["unexplained"], [], None, M) is None


def test_a_kind_far_from_their_level_gives_way_to_one_near_it():
    # Someone who plays a bit (800) and missed the first one: the only "move"
    # and "reply" positions are far above them, so another easy one comes.
    assert choose_moment(["n1", "m1", "r1"], _done("incorrect"), 800, M) == "n1"


def test_the_shipped_bank_keeps_a_beginner_near_their_level():
    moments = load_moments()
    ids, attempts = list(moments), []
    for verdict in ("incorrect", "incorrect", "incorrect"):
        chosen = choose_moment(ids, attempts, 800, moments)
        assert moments[chosen]["rating"] <= 1000, (chosen, moments[chosen])
        ids.remove(chosen)
        attempts = attempts + _done(verdict)[-1:]
        attempts[-1]["created_at"] = str(len(attempts))


def test_motivation_picks_the_first_kind_only():
    from services.onboarding_moments import LEAD_FOR_MOTIVATION
    assert choose_moment(M, [], 1250, M, lead="reply") == "r1"
    assert choose_moment(M, [], 1250, M, lead="move") == "m1"
    # Then the usual rotation follows from there.
    assert choose_moment(M, _done("skipped"), 1250, M, lead="move") == "r1"
    assert set(LEAD_FOR_MOTIVATION.values()) <= set(MOMENT_ORDER)


# ── the other notice questions: mate in one, a free piece (2026-12-14) ──────
from services.position_reasons import (                        # noqa: E402
    free_piece_captures, mating_moves, nothing_to_take)


def test_every_mate_in_one_counts():
    # Two mates: the question is whether one exists, so both are found.
    two = chess.Board("k7/8/1K6/8/8/8/8/Q6R w - - 0 1")
    assert "h1h8" in {m.uci() for m in mating_moves(two)}
    assert len(mating_moves(two)) >= 2
    assert mating_moves(chess.Board()) == []


def test_a_free_piece_must_survive_every_recapture():
    take = chess.Move.from_uci("d2d5")
    loose = chess.Board("4k3/8/8/3n4/8/8/3R4/4K3 w - - 0 1")
    assert free_piece_captures(loose) == [take]
    # Guarded by a pawn: the rook is lost for the knight.
    assert free_piece_captures(chess.Board("4k3/8/4p3/3n4/8/8/3R4/4K3 w - - 0 1")) == []
    # An x-ray: the rook on d8 stands behind the knight.
    xray = chess.Board("3rk3/8/8/3n4/8/8/3R4/4K3 w - - 0 1")
    assert free_piece_captures(xray) == []
    assert nothing_to_take(xray)


def test_a_capture_that_mates_is_a_mate_not_a_free_piece():
    # Qxd1 takes a loose rook and is checkmate: that is the mate-in-one lesson.
    board = chess.Board("3r2k1/5ppp/8/8/8/8/5PPP/3R2K1 b - - 0 1")
    takes = chess.Move.from_uci("d8d1")
    assert takes in mating_moves(board)
    assert takes not in free_piece_captures(board)


def test_a_no_never_hides_a_free_pawn():
    # Nothing but a loose pawn to take: that is something for free.
    assert not nothing_to_take(chess.Board("4k3/8/8/3p4/8/8/3R4/4K3 w - - 0 1"))


def test_the_shipped_notice_questions_are_of_three_kinds_and_proved_both_ways(rows):
    notice = {k: m for k, m in load_moments().items() if m["moment"] == "notice"}
    assert {m["kind"] for m in notice.values()} == {"fork", "mate", "free"}
    for item_id, m in notice.items():
        board, yes = chess.Board(rows[item_id]["fen"]), rows[item_id]["accept"] == ["yes"]
        assert m["note"], item_id
        if m["kind"] == "mate":
            assert bool(mating_moves(board)) == yes, item_id
            if yes:
                assert chess.Move.from_uci(m["move"]) in mating_moves(board)
        if m["kind"] == "free":
            if yes:
                assert chess.Move.from_uci(m["move"]) in free_piece_captures(board)
                assert chess.Move.from_uci(m["move"]) not in mating_moves(board), item_id
            else:
                assert nothing_to_take(board), item_id


def test_a_beginner_meets_a_different_question_each_time():
    moments = load_moments()
    for rating in (600, 800, 1000):
        ids, attempts, kinds = list(moments), [], []
        for turn in range(9):
            chosen = choose_moment(ids, attempts, rating, moments)
            if moments[chosen]["moment"] == "notice":
                kinds.append(moments[chosen]["kind"])
            ids.remove(chosen)
            attempts.append({"context": "first_lesson", "verdict": "skipped",
                             "created_at": str(turn), "item_id": chosen})
        # Every kind once before any comes back, and never the same twice running.
        assert len(set(kinds[:3])) == 3, (rating, kinds)
        assert all(a != b for a, b in zip(kinds, kinds[1:])), (rating, kinds)
