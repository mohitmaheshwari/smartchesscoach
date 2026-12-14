"""The coach only says "go and take it" when taking is the right move.

report_2026-12-14, false claim 5, Play with Coach 2 lesson game after 7...Nb4:

    "Nb4 - but the coach left one of its pieces loose. Look for the capture.
     Which of the coach's pieces can you win?"

The only capture was Bxh8, and it scores -3.69 against -2.44 for the quiet
Rd1, because ...Nxc2+ forks king and rook. The prompt came from
coach_blunder_guard.material_hung_after -- a static exchange count. It counts
wood. It cannot see a fork two plies away, so it sent the student after a rook
that was not there to be won.

The fix is one search, run once, when the move is played:
TeachingMoveSelectorV2.student_best_reply -> coach_opponent.last_teaching_
context -> move_history -> v2_context -> the caption fact
coach_best_reply_takes_the_loose_piece. Both variants that point a student at a capture
gate on it, and an absent search means the card says nothing about capturing
-- never "go ahead".

Run directly:
    python -m pytest tests/test_look_for_the_capture_only_when_taking_is_right.py
"""
import os
import sys

import chess
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services.live_v5_teaching import coach_move_narration_for_live_move as narrate  # noqa: E402

ENGINE = "C:/Users/MIISCO/chess-tools/engine/stockfish/stockfish-windows-x86-64-universal.exe"

# A real loose piece: the coach plays e5 and leaves its queen on d4, which
# Rxd4 (d1d4) wins -- and Rxd4 is also the engine's own best reply here
# (verified at depth 12: best = d1d4, -596cp for the coach).
LOOSE = "rnb1kb1r/pp2pppp/5n2/2P5/3q1B2/2N5/PPP1PPPP/3RKBNR b Kkq - 1 6"
LOOSE_SAN = "e5"
LOOSE_CAPTURE_UCI = "d1d4"


def said(fen, san, colour, reply_uci, **kw):
    return narrate(
        fen_before=fen, played_san=san, user_color=colour,
        v2_context={"v2": True, "student_best_reply_uci": reply_uci},
        **kw,
    )["explanation"]


# ─── THE FACT ─────────────────────────────────────────────────────


def _facts(reply_uci):
    from services.caption_pipeline import inject_coach_move_facts

    board = chess.Board(LOOSE)
    move = board.parse_san(LOOSE_SAN)
    facts = {}
    inject_coach_move_facts(
        facts,
        board_before=board,
        move=move,
        user_color="white",
        coach_move_context={"v2": True, "student_best_reply_uci": reply_uci},
    )
    return facts


def test_the_static_count_still_sees_the_loose_piece():
    """The exchange count is not wrong about the wood. It is only not the
    whole answer, so it stays and the search sits on top of it."""
    facts = _facts(LOOSE_CAPTURE_UCI)
    assert facts["coach_move_is_sound"] is False
    assert facts["coach_left_piece_loose"] is True


def test_the_capture_is_endorsed_when_the_search_chose_it():
    assert _facts(LOOSE_CAPTURE_UCI)["coach_best_reply_takes_the_loose_piece"] is True


def test_the_capture_is_not_endorsed_when_the_search_chose_otherwise():
    """The tester's case in one line: the count says take the rook, the
    search says play something that is not a capture of that square."""
    assert _facts("b8c6")["coach_best_reply_takes_the_loose_piece"] is False


# Two ways to take the same loose queen: the counted one (Rxd4, d8d4) and
# another (Nxd4, c6d4). Verified with python-chess: material_hung_after
# counts 900 on d8d4, and d4 has exactly these two takers.
TWO_TAKERS = "3rk3/ppp1pppp/2n5/8/8/8/PPP1PPPP/3QK3 w - - 0 1"
TWO_TAKERS_SAN = "Qd4"


def _facts_for(fen, san, reply_uci):
    from services.caption_pipeline import inject_coach_move_facts

    board = chess.Board(fen)
    facts = {}
    inject_coach_move_facts(
        facts,
        board_before=board,
        move=board.parse_san(san),
        user_color="black",
        coach_move_context={"v2": True, "student_best_reply_uci": reply_uci},
    )
    return facts


def test_another_piece_taking_the_same_square_still_counts():
    """The card never says WHICH piece takes -- it asks "which of the coach's
    pieces can you win?". Measured over 60 positions where the count said a
    piece was free: the engine took it with the counted piece in 42, took the
    SAME SQUARE with a different piece in 15, and did something else in 3.
    Gating on the exact move would have thrown those 15 true cards away."""
    for taker in ("d8d4", "c6d4"):
        facts = _facts_for(TWO_TAKERS, TWO_TAKERS_SAN, taker)
        assert facts["coach_move_is_sound"] is False, taker
        assert facts["coach_best_reply_takes_the_loose_piece"] is True, taker


def test_a_reply_that_is_not_a_capture_at_all_is_not_endorsed():
    assert _facts_for(TWO_TAKERS, TWO_TAKERS_SAN,
                      "e8f8")["coach_best_reply_takes_the_loose_piece"] is False


def test_a_capture_somewhere_else_is_not_endorsed():
    """Taking a different piece elsewhere does not make "the coach left one
    of its pieces loose" the right thing to say about the counted one."""
    board = chess.Board(LOOSE)
    after = board.copy()
    after.push_san(LOOSE_SAN)
    elsewhere = [m for m in after.legal_moves
                 if after.is_capture(m) and m.to_square != chess.D4]
    assert elsewhere, "the position needs another capture for this test"
    for move in elsewhere:
        assert _facts(move.uci())["coach_best_reply_takes_the_loose_piece"] is False, \
            after.san(move)


def test_an_illegal_reply_is_not_endorsed():
    assert _facts("a1a8")["coach_best_reply_takes_the_loose_piece"] is False
    assert _facts("not-a-move")["coach_best_reply_takes_the_loose_piece"] is False


def test_no_search_is_not_permission():
    for missing in (None, "", "   "):
        assert _facts(missing)["coach_best_reply_takes_the_loose_piece"] is False, missing


def test_a_sound_move_is_never_endorsed_either():
    from services.caption_pipeline import inject_coach_move_facts

    quiet = chess.Board()
    facts = {}
    inject_coach_move_facts(
        facts,
        board_before=quiet,
        move=quiet.parse_san("e4"),
        user_color="black",
        coach_move_context={"v2": True, "student_best_reply_uci": "e7e5"},
    )
    assert facts["coach_move_is_sound"] is True
    assert facts["coach_best_reply_takes_the_loose_piece"] is False


# ─── THE WORDS THE STUDENT READS ──────────────────────────────────


def test_the_student_is_sent_after_a_piece_the_search_agrees_about():
    assert "left one of its pieces loose" in said(
        LOOSE, LOOSE_SAN, "white", LOOSE_CAPTURE_UCI)


def test_the_student_is_not_sent_after_a_piece_that_costs_them():
    words = said(LOOSE, LOOSE_SAN, "white", "b8c6")
    assert "left one of its pieces loose" not in words
    assert "Look for the capture" not in words
    assert "can be taken" not in words


def test_an_unsearched_move_says_nothing_about_capturing():
    words = said(LOOSE, LOOSE_SAN, "white", None)
    assert "left one of its pieces loose" not in words
    assert "Look for the capture" not in words


def test_the_card_still_says_something():
    """Falling through must not leave the student with a blank card."""
    for reply in (LOOSE_CAPTURE_UCI, "b8c6", None):
        assert said(LOOSE, LOOSE_SAN, "white", reply).strip(), reply


def test_both_capture_variants_are_gated():
    import io
    import json

    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "data", "captions", "R17_coach_move.json")
    rule = json.loads(io.open(path, encoding="utf-8").read())
    gated = {
        entry["variant"]: entry["when"]
        for entry in rule["select_variant"]
        if entry.get("variant") in ("coach_left_loose", "coach_overreach")
    }
    assert set(gated) == {"coach_left_loose", "coach_overreach"}
    for variant, when in gated.items():
        assert when.get("coach_best_reply_takes_the_loose_piece") is True, variant
    assert "coach_best_reply_takes_the_loose_piece" in rule["fact_glossary"]


def test_no_other_variant_tells_a_student_to_capture():
    """If a third variant ever starts saying "look for the capture" it has
    to be gated too. This is the tripwire."""
    import io
    import json

    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "data", "captions", "R17_coach_move.json")
    rule = json.loads(io.open(path, encoding="utf-8").read())
    gated = {"coach_left_loose", "coach_overreach", "coach_capture"}
    for name, body in rule["variants"].items():
        if name in gated:
            continue
        text = " ".join(str(v) for v in body.values()).lower()
        assert "look for the capture" not in text, name
        assert "can be taken" not in text, name


# ─── THE SEARCH ITSELF ────────────────────────────────────────────


@pytest.mark.skipif(not os.path.exists(ENGINE), reason="no local stockfish")
def test_the_search_names_the_students_reply():
    from coach_play.teaching.move_selector_v2 import TeachingMoveSelectorV2

    selector = TeachingMoveSelectorV2(stockfish_path=ENGINE, user_rating=1200)
    try:
        board = chess.Board(LOOSE)
        board.push_san(LOOSE_SAN)
        reply = selector.student_best_reply(board)
        assert reply is not None
        assert reply.uci() == LOOSE_CAPTURE_UCI, board.san(reply)
    finally:
        selector._close_engine()


@pytest.mark.skipif(not os.path.exists(ENGINE), reason="no local stockfish")
def test_a_finished_game_is_not_searched():
    from coach_play.teaching.move_selector_v2 import TeachingMoveSelectorV2

    selector = TeachingMoveSelectorV2(stockfish_path=ENGINE, user_rating=1200)
    try:
        mated = chess.Board("rnb1kbnr/pppp1ppp/8/4p3/6Pq/5P2/PPPPP2P/RNBQKBNR w KQkq - 1 3")
        assert mated.is_game_over()
        assert selector.student_best_reply(mated) is None
        assert selector.engine is None, "a finished game must not even start an engine"
    finally:
        selector._close_engine()


def test_a_dead_engine_answers_nothing_rather_than_guessing():
    from coach_play.teaching.move_selector_v2 import TeachingMoveSelectorV2

    selector = TeachingMoveSelectorV2(stockfish_path="/no/such/engine", user_rating=1200)
    assert selector.student_best_reply(chess.Board()) is None


# ─── THE PLUMBING ─────────────────────────────────────────────────


def test_the_answer_reaches_the_card_from_where_the_move_was_chosen():
    """One search, carried: coach_opponent -> move_history -> v2_context ->
    the fact. Each hop is a place the answer used to stop."""
    import inspect

    import routes.coach_play as route
    from coach_play.coach_opponent import PedagogicalOpponent

    chosen = inspect.getsource(PedagogicalOpponent.get_move)
    assert "student_best_reply" in chosen

    carried = inspect.getsource(route)
    assert '"student_best_reply_uci": teaching_context.get("student_best_reply_uci")' in carried
    assert '"student_best_reply_uci": last_coach_move.get("student_best_reply_uci")' in carried


def test_the_search_runs_on_the_move_actually_played():
    """The blunder guard and the punish override can both replace the
    selector's choice. Searching before them answers about a move nobody
    sees."""
    import inspect

    from coach_play import coach_opponent

    source = inspect.getsource(coach_opponent)
    guard = source.index("_apply_punish_override(board, human_selected)")
    search = source.index("selector.student_best_reply(board_after)")
    assert search > guard, "the search must come after the overrides"
