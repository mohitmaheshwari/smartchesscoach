"""R148 gate run 2: the four fixes, each with a test that fails on 8951ae258.

Positions are hand-built in the same shapes as the gate's findings; no
student game lines or ids are used.
"""
import sys
from datetime import datetime, timezone
from pathlib import Path

import chess
import pytest

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))

from services.verified_puzzle_feedback import build_verified_puzzle_feedback  # noqa: E402


# ---------------------------------------------------------------- item 1 --
# The gate's shape: the best move is Rxf6 from h6. The stored discovery is a
# later move -- the h7 pawn leaves and the h1 rook checks the h8 king -- and a
# discovered check keeps the king's square as `checked_square`.
LATER_CHECK_FEN = "7k/7P/5n1R/8/8/8/8/6KR w - - 0 1"
LATER_CHECK_FACT = {
    "slider_piece": "rook",
    "slider_square": "h1",
    "vacated_square": "h7",
    "target_piece": "king",
    "checked_square": "h8",
    "checkmate": False,
    "discovery_ply_in_line": 2,
    "discovery_is_immediate": False,
}

# A discovery that really is on the best move: Ng5 leaves e4 and the e1 rook
# now hits the queen on e7.
NOW_FEN = "6k1/4q3/8/8/4N3/8/8/4R1K1 w - - 0 1"
NOW_FACT = {
    "slider_piece": "rook",
    "slider_square": "e1",
    "vacated_square": "e4",
    "target_piece": "queen",
    "target_square": "e7",
    "discovery_ply_in_line": 0,
    "discovery_is_immediate": True,
}

# A discovered check on the best move itself: Nc3 leaves e4, the e1 rook
# checks the e8 king.
NOW_CHECK_FEN = "4k3/8/8/8/4N3/8/8/4R1K1 w - - 0 1"
NOW_CHECK_FACT = {
    "slider_piece": "rook",
    "slider_square": "e1",
    "vacated_square": "e4",
    "target_piece": "king",
    "checked_square": "e8",
    "discovery_ply_in_line": 0,
    "discovery_is_immediate": True,
}


def _discovery_puzzle(fen, best_uci, fact):
    return {
        "fen": fen,
        "best_move_uci": best_uci,
        "source": "your_game",
        "verified_admission": {
            "status": "specific",
            "concept_id": "tactic.discovered_attack",
            "verifier_facts": [fact],
        },
    }


def test_a_later_discovery_is_not_said_on_the_first_move():
    puzzle = _discovery_puzzle(LATER_CHECK_FEN, "h6f6", LATER_CHECK_FACT)
    for correct, played in ((False, "h6h5"), (True, "h6f6")):
        out = build_verified_puzzle_feedback(puzzle, played, correct=correct)
        assert "None" not in out["feedback"]
        assert "clears h7" not in out["why"]
        assert "uncovering" not in out["why"]
        # What is said instead is true on the board.
        assert out["why"] == "Rxf6 takes the knight on f6."


def test_the_gate_board_really_has_no_discovery_after_rxf6():
    board = chess.Board(LATER_CHECK_FEN)
    board.push_uci("h6f6")
    assert chess.H1 not in board.attackers(chess.WHITE, chess.H8)


def test_a_discovery_on_the_best_move_is_still_named():
    out = build_verified_puzzle_feedback(
        _discovery_puzzle(NOW_FEN, "e4g5", NOW_FACT), "e4g5", correct=True)
    assert out["why"] == (
        "Ng5 clears e4, uncovering the rook on e1 against the queen on e7.")


def test_a_discovered_check_names_the_kings_square():
    out = build_verified_puzzle_feedback(
        _discovery_puzzle(NOW_CHECK_FEN, "e4c3", NOW_CHECK_FACT),
        "e4c3", correct=True)
    assert out["why"] == (
        "Nc3+ clears e4, uncovering the rook on e1 against the king on e8.")


def test_a_fact_whose_squares_do_not_match_the_board_is_not_said():
    wrong = dict(NOW_FACT, slider_square="a1")
    out = build_verified_puzzle_feedback(
        _discovery_puzzle(NOW_FEN, "e4g5", wrong), "e4g5", correct=True)
    assert "uncovering" not in out["why"]
    assert "None" not in out["feedback"]


# ---------------------------------------------------------------- item 2 --
# The gate's shape, hand-built: the white knight on c4 has stood on the black
# queen on b6; Black plays Bc5, leaving it, and Nxb6 takes it.
STANDING_FEN = "5bk1/8/1q6/8/2N5/8/8/7K b - - 0 1"


def _lost_rows(game_id="G-test-1"):
    return [
        {"game_id": game_id, "ply": 40, "move_number": 20, "cp_loss": 700,
         "fen_before": STANDING_FEN, "move_uci": "f8c5"},
        {"game_id": game_id, "ply": 42, "move_number": 21, "cp_loss": 0,
         "fen_before": None, "move_uci": None,
         "opponent_previous": {"move_san": "Nxb6"}},
    ]


def _answered_rows(n, game_id="G-test-2"):
    return [{"game_id": game_id, "ply": 2 * i, "move_number": i,
             "responded_to_threat": True, "ignored_opponent_threat": False}
            for i in range(1, n + 1)]


def test_a_piece_left_under_a_standing_attack_is_found():
    from services import player_behaviour_reading as pbr

    lost = pbr.lost_to_a_standing_threat(_lost_rows())
    assert lost and lost["piece"] == "queen" and lost["square"] == "b6"
    assert lost["move_san"] == "Bc5" and lost["reply_san"] == "Nxb6"


def test_a_piece_moved_onto_an_attacked_square_is_not_this_rule():
    from services import player_behaviour_reading as pbr

    rows = _lost_rows()
    # The queen itself steps to a6, where nothing attacks it: no standing threat.
    rows[0] = dict(rows[0], move_uci="b6a6")
    rows[1] = dict(rows[1], opponent_previous={"move_san": "Nb6"})
    assert pbr.lost_to_a_standing_threat(rows) is None


def test_no_threat_praise_when_the_same_games_lost_material_to_a_threat():
    from services import player_behaviour_reading as pbr

    order = ["G-test-2", "G-test-1"]
    clean = pbr.axis_rates(_answered_rows(30), game_order=order, band="beginner_high")
    row = clean["axis:threat_answered"]
    assert pbr.praise_allowed("axis:threat_answered", row), "a clean record is praised"

    rows = _answered_rows(30) + _lost_rows()
    axes = pbr.axis_rates(rows, game_order=order, band="beginner_high")
    row = axes["axis:threat_answered"]
    assert row["lost_to_threat"]["game_id"] == "G-test-1"
    # The rate alone would still beat his band ...
    assert pbr.better_than_peers("axis:threat_answered", row["wrong"], row["chances"], row["band"])
    # ... but the praise is withheld, in both places that offer it.
    assert pbr.praise_allowed("axis:threat_answered", row) is None
    from services.objective_practice import strength_is_a_habit
    assert strength_is_a_habit("responded_to_threat", axes) is None


def test_the_chat_check_then_refuses_the_d5_sentence():
    """End to end from the stored axes: the coach file's read no longer lists
    the trait, so the chat check refuses the D5 sentence. With the branch
    alone it passed, because the trait was listed (gate net log, D5 call)."""
    from services import player_behaviour_reading as pbr
    from services.coach_chat import voice_violations
    from services.coaching_conversation_runtime import StudentContext
    from services.player_coach_file import student_read

    d5 = "I do know you answer your opponent\u2019s threats well."
    order = ["G-test-2", "G-test-1"]
    for rows, refused in ((_answered_rows(30), False),
                          (_answered_rows(30) + _lost_rows(), True)):
        axes = pbr.axis_rates(rows, game_order=order, band="beginner_high")
        read = student_read({"user_id": "u", "behaviour_axes": axes})
        held = {v["check"] for v in voice_violations(
            d5, student=StudentContext(rating=1300, game_read=read))}
        assert ("trait_not_backed" in held) is refused


# ---------------------------------------------------------------- item 3 --
async def _retried_history():
    """D3: the FIX row answered wrong. D4: the same position retried, right."""
    from datetime import datetime, timezone

    from services import answer_memory as am
    from services import daily_plan as dp
    from tests.test_coaching_relationship_read import UID, _DB
    from tests.test_fix_next_step import MATE

    d3 = datetime(2026, 12, 15, 18, tzinfo=timezone.utc)
    d4 = datetime(2026, 12, 16, 18, tzinfo=timezone.utc)

    def row(done):
        return {"id": "fix:find:g1:20", "slot": "fix", "kind": "fix", "action": "open",
                "plan_action": "find", "ref": "g1:20", "url": "/game/g1?move=20",
                "step_key": MATE, "done_at": done}

    history = [{"day": "2026-12-15", "tasks": [row(d3)]},
               {"day": "2026-12-16", "tasks": [row(d4)]}]
    db = _DB()
    db.coaching_topics.docs.append({"user_id": UID, "topic_key": "missed_tactic", "events": [
        {"type": "repeated", "surface": am.FIND_SURFACE, "answer": "wrong",
         "ref": {"kind": "solve_attempt", "id": "g1_m20"}, "at": d3},
        {"type": "practised_with_help", "surface": am.FIND_SURFACE, "answer": "right_with_help",
         "ref": {"kind": "solve_attempt", "id": "g1_m20"}, "at": d4}]})
    return dp, await dp.fix_answers(db, UID, history)


@pytest.mark.asyncio
async def test_a_right_retry_wins_over_the_first_wrong_answer():
    dp, out = await _retried_history()
    assert dp.last_fix_answer(out)["answer"] == "right_with_help"


@pytest.mark.asyncio
async def test_the_next_card_does_not_say_the_idea_got_away():
    from tests.test_fix_next_step import FILE, WEEK

    dp, out = await _retried_history()
    card = dp.pick_fix(FILE, WEEK, dp.last_fix_answer(out))
    assert card["reason_code"] != dp.FIX_AFTER_WRONG
    assert "got away" not in card["text"]


# ---------------------------------------------------------------- item 4 --
def _king_row(gid, move, **extra):
    return {"game_id": gid, "move_number": move, "color": "white", "ply": move * 2,
            "missed_pattern": "king_safety", "cp_loss": 300, **extra}


_GAMES = [{"game_id": g} for g in ("K1", "K2", "K3", "K4")]
_NEW_RULE = {"deriver_identity": {"dependencies": {"cognitive_gap_subtypes": "x"}}}


def test_a_stale_king_label_is_not_objective_evidence():
    from services.objective_reading import _worst_misses

    rows = [
        _king_row("K1", 18, subtype="ignored_king_attack"),               # old rule: stale
        _king_row("K2", 20, subtype="ignored_king_attack", **_NEW_RULE),  # today's rule
        _king_row("K3", 22, subtype=None),                                 # nothing shown at the king
        _king_row("K4", 24, subtype="king_walked_into_attack"),
    ]
    ids = [m["game_id"] for m in _worst_misses(_GAMES, rows).get("king_safety", [])]
    assert ids == ["K2", "K4"]


def test_the_same_reading_after_games_and_moves_emptied_the_stale_label():
    from services.cognitive_gap_subtypes import without_unbacked_king_labels
    from services.objective_reading import _worst_misses

    rows = without_unbacked_king_labels([_king_row("K1", 18, subtype="ignored_king_attack")])
    assert _worst_misses(_GAMES, rows) == {}


def test_other_topics_are_untouched():
    from services.objective_reading import _worst_misses

    row = dict(_king_row("K1", 18), missed_pattern="piece_safety")
    assert [m["game_id"] for m in _worst_misses(_GAMES, [row])["piece_safety"]] == ["K1"]


# ---------------------------------------------------------------- item 5 --
# A week step is carried only from a week row of the previous seven days.
# S10's stored week rows end on 16 Nov; at the R148 rebuild, ensure_week took
# that row as "last week" a month later and carried its step forward.
_OLD_KEY = "habit:old"


def _week_prev(week_start):
    started = datetime(2026, 11, 16, tzinfo=timezone.utc)
    return {"week_start": week_start, "step_key": _OLD_KEY, "step": {"key": _OLD_KEY, "title": "Old step"},
            "step_started": started, "baseline": None}


_WEEK_PLAN = {"steps": [{"key": "habit:new", "title": "Today's first step"}, {"key": _OLD_KEY, "title": "Old step"}]}


def test_a_week_row_from_a_month_ago_is_not_carried():
    from services import player_plan_week as ppw

    now = datetime(2026, 12, 14, 9, tzinfo=timezone.utc)
    row = ppw.build_row("u", "2026-12-14", _WEEK_PLAN, _week_prev("2026-11-16"), [], [], {}, [], None, now)
    assert row["step_key"] == "habit:new"          # a fresh decide from the plan
    assert row["verdict"] is None and row["previous_step_key"] is None


def test_last_weeks_row_is_still_carried():
    from services import player_plan_week as ppw

    now = datetime(2026, 12, 14, 9, tzinfo=timezone.utc)
    row = ppw.build_row("u", "2026-12-14", _WEEK_PLAN, _week_prev("2026-12-07"), [], [], {}, [], None, now)
    assert row["step_key"] == _OLD_KEY and row["previous_step_key"] == _OLD_KEY


# ---------------------------------------------------------------- item 6 --
# Gate run 3: D3 answers the FIX position wrong, D4 retries it right. Both are
# practised_with_help on the same solve_attempt, so record_once dropped the D4
# answer and the day card still said the idea "got away". A different result is
# now kept whatever the day; the same result is still one event. Through find_answered.
async def _find(db, correct, at, pid="g0_m10"):
    from services import answer_memory as am
    from tests.test_answer_memory import FEN
    from tests.test_coaching_relationship_read import UID

    db.puzzle_attempts.docs.append({"user_id": UID, "puzzle_id": pid})
    attempt = {"puzzle_id": pid, "correct": correct, "at": at, "measurement": {"assistance": "not_measured"}}
    return await am.find_answered(db, UID, attempt, {"fen": FEN, "pattern_type": "calculation_depth"},
                                  asked_first=True)


def _find_events(db):
    from services import answer_memory as am
    from tests.test_answer_memory import _topic
    from tests.test_fix_answer_memory import TOPIC

    return [e for e in (_topic(db, TOPIC) or {}).get("events") or [] if e.get("surface") == am.FIND_SURFACE]


D3 = datetime(2026, 12, 16, 10, tzinfo=timezone.utc)
D4 = datetime(2026, 12, 17, 10, tzinfo=timezone.utc)


@pytest.mark.asyncio
async def test_a_right_retry_on_a_later_day_is_stored():
    from tests.test_fix_answer_memory import _db

    db = _db()
    await _find(db, False, D3)
    await _find(db, True, D4)
    assert [e["answer"] for e in _find_events(db)] == ["wrong", "right_with_help"]


@pytest.mark.asyncio
async def test_the_stored_retry_is_what_the_day_card_reads():
    from services import daily_plan as dp
    from tests.test_coaching_relationship_read import UID
    from tests.test_fix_answer_memory import STEP, _db

    db = _db()
    await _find(db, False, D3)
    await _find(db, True, D4)

    def row(done):
        return {"id": "fix:find:g0:10", "slot": "fix", "kind": "fix", "action": "open", "plan_action": "find",
                "ref": "g0:10", "url": "/game/g0?move=10", "step_key": STEP, "done_at": done}

    out = await dp.fix_answers(db, UID, [{"day": "2026-12-16", "tasks": [row(D3)]},
                                         {"day": "2026-12-17", "tasks": [row(D4)]}])
    assert dp.last_fix_answer(out)["answer"] == "right_with_help"


@pytest.mark.asyncio
async def test_a_right_retry_the_same_day_is_stored():
    # The common case: wrong, the review shows the move, right on the retry, all on one day.
    from datetime import timedelta

    from tests.test_fix_answer_memory import _db

    db = _db()
    await _find(db, False, D3)
    await _find(db, True, D3 + timedelta(minutes=5))
    assert [e["answer"] for e in _find_events(db)] == ["wrong", "right_with_help"]


@pytest.mark.asyncio
async def test_the_same_result_again_is_still_one_event():
    # A reload, or the same result on a later day, is not a new answer.
    from datetime import timedelta

    from tests.test_fix_answer_memory import _db

    db = _db()
    await _find(db, False, D3)
    await _find(db, False, D3)
    await _find(db, False, D3 + timedelta(days=1))
    assert [e["answer"] for e in _find_events(db)] == ["wrong"]
