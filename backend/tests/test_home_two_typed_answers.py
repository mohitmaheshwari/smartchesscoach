"""His own words, read on the board (services/said_on_board.py and
home_two_student.read_said; chessguru_tasks/HOME_AND_MY_COACH.md sections
16-18 and 55).

The real talk: "When you played Qd4, what were you looking at?" -- "I was
setting up mate on f2." -- "Thank you. That tells me more than the move
does." -- and the same advice again. Here the same kind of move, on a real
board: Black's queen goes to d4 beside the bishop on c5, so Qxf2 would be
checkmate if White did nothing -- but White's knight on f3 takes the queen.
Every position is played with python-chess; the moment is built by Progress
2's own `moment`, the same input the page gets.
"""
import asyncio
import sys
from datetime import datetime, timezone
from pathlib import Path

import chess

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services import coaching_relationship as cr  # noqa: E402
from services import home_two_student as h2  # noqa: E402
from services import progress_two as p2  # noqa: E402
from services import said_on_board as sob  # noqa: E402

DAY = datetime(2026, 12, 14, 9, 0, tzinfo=timezone.utc)
# 1.e4 e5 2.Nf3 Bc5 3.d3 d5 4.exd5 ... reduced to the point: Black to play,
# queen on d8 with the d-file open, bishop on c5 aiming at f2.
FEN = "rnbqk1nr/ppp2ppp/8/2b1p3/4P3/3P1N2/PPP2PPP/RNBQKB1R b KQkq - 0 5"
GAME = {"game_id": "gq", "user_color": "black", "played_at_utc": DAY, "platform": "lichess"}
ROW = {"game_id": "gq", "ply": 10, "move_number": 5, "color": "black", "fen_before": FEN,
       "move_uci": "d8d4", "missed_pattern": "piece_safety", "subtype": "simple_hang",
       "severity": "critical", "cp_loss": 700}


def qd4(**row):
    one = p2.moment(dict(ROW, **row), None, GAME, "m1")
    assert one and one["played"]["uci"] == dict(ROW, **row)["move_uci"]
    return one


def said(turns):
    return " ".join(" ".join(t.get("lines") or []) for t in turns if t.get("kind") == "say")


# --------------------------------------------------------------------------
# The board facts the reader rests on
# --------------------------------------------------------------------------
def test_the_position_is_what_the_test_says():
    board = chess.Board(FEN)
    board.push_san("Qd4")
    nxt = sob.his_next(board)
    assert [nxt.san(m) for m in sob.mates(nxt)] == ["Qxf2#"]
    assert p2.can_be_won(board, chess.D4)            # Nxd4 wins the queen


def test_words_are_read_for_squares_moves_and_plain_words():
    w = sob.words("I wanted qxf2, the mate on F2 with my queen")
    assert w["moves"] == ["qxf2"] and w["squares"] == [chess.F2]
    assert w["pieces"] == [chess.QUEEN] and "mate" in w["groups"]
    # A square inside a move he typed is that move's, not a second square.
    assert sob.words("Nf3 was the idea")["squares"] == []


def test_a_check_he_could_already_give_is_not_what_his_move_was_for():
    # Bb4+ was there before Qd4; Qxe4+ is the check Qd4 made possible.
    c = sob.claim(FEN, "d8d4", "I wanted to check his king")
    assert c["code"] == "aim_check" and c["check_san"] == "Qxe4+"


# --------------------------------------------------------------------------
# Section 16: the Qd4 answer is examined, not thanked
# --------------------------------------------------------------------------
def test_mate_on_f2_is_confirmed_then_their_reply_is_asked_for():
    one = qd4()
    turns = h2.reply_turns(one, "", "I was setting up mate on f2.")
    assert turns[0] == {"id": "s1q:you", "kind": "student", "said": "I was setting up mate on f2.",
                        "read": "aim_mate"}
    assert turns[1]["lines"] == ["You are right. If they did nothing, Qxf2# would be checkmate.",
                                 "But it was their move first."]
    assert h2.HEARD_TYPED not in said(turns)
    board = next(t for t in turns if t["id"] == h2.BOARD)
    assert board["input"] == "move" and board["side_to_move"] == "white"
    assert chess.Board(board["fen"]).piece_at(chess.D4) == chess.Piece(chess.QUEEN, chess.BLACK)
    assert turns[-1]["id"] == h2.BOARD_ASK
    # He finds it: the knight takes the queen.
    end = h2.after_the_second_question(one, h2.BOARD_ASK, {"move": "f3d4", "move_san": "Nxd4"})
    assert "Yes, their knight can take it." in said(end)
    assert end[-1]["id"] == h2.PLAY


def test_a_mate_the_board_does_not_have_is_said_so_and_he_shows_his_idea():
    one = qd4()
    turns = h2.reply_turns(one, "", "I was going for mate on f3")
    assert turns[0]["read"] == "aim_mate_not"
    assert turns[1]["lines"] == ["I looked. Even if they did nothing, there was no checkmate on f3 in one move."]
    show = next(t for t in turns if t["id"] == h2.SHOW)
    # His turn again on the position after Qd4: "if they did nothing".
    assert show["side_to_move"] == "black" and show["input"] == "move"
    assert turns[-1]["id"] == h2.SHOW_ASK
    end = h2.after_the_second_question(one, h2.SHOW_ASK, {"move": "d4f2", "move_san": "Qxf2#"})
    assert end[0]["said"] == "Qxf2#"
    assert "If they did nothing: Qxf2# would be checkmate." in said(end)
    assert "But it was their move first." in said(end)


def test_three_explanations_lead_to_three_different_coachings():
    """Section 55: at least three explanations, three different replies, each
    resting on this board."""
    one = qd4(time_flag="time_pressure_blunder", time_left_seconds=12)
    mate = h2.reply_turns(one, "", "I was setting up mate on f2")
    take = h2.reply_turns(one, "", "I wanted to take their pawn on b2")
    rushed = h2.reply_turns(one, "", "I felt rushed")
    missed = h2.reply_turns(one, "", "I did not see their knight")
    replies = [said(mate), said(take), said(missed)]
    assert len(set(replies)) == 3
    assert "Yes. If they did nothing: Qxb2 takes their pawn. But then your queen could be taken." in said(take)
    # The clock, read off this move: one follow-up in words, not a board.
    assert [t["kind"] for t in rushed] == ["student", "ask"]
    assert rushed[-1]["text"] == h2.FOLLOW_CLOCK_ASK
    assert rushed[-1]["choices"][0] == {"id": "clock_low", "label": "I had very little time left"}
    end = h2.after_the_second_question(one, h2.FOLLOW, {"choice": "clock_low"})
    assert end[0]["said"] == "I had very little time left"
    assert h2.CLOCK_HEARD["clock_low"] in said(end)
    # Not seeing it is shown on the board, as the tapped answer is.
    assert any(t.get("id") == h2.BOARD for t in missed)


def test_no_clock_answer_is_offered_without_the_clock_saying_so():
    rushed = h2.reply_turns(qd4(), "", "I felt rushed")
    assert all(not c["id"].startswith("clock_") for c in rushed[-1]["choices"])
    assert rushed[-1]["text"] == h2.FOLLOW_ASK


def test_the_first_question_offers_the_mate_he_set_up():
    """Section 17: a choice from this board, offered because it is true."""
    one = qd4()
    choices = h2.choices_for(one)
    assert {"id": "aim_mate", "label": "I was setting up checkmate on f2"} in choices
    turns = h2.reply_turns(one, "aim_mate", "")
    assert turns[1]["lines"] == ["Checkmate on f2 was a real threat.", "But look at what it left."]
    assert any(t.get("id") == h2.BOARD for t in turns)


def test_a_move_he_did_not_set_up_a_mate_with_offers_no_mate_choice():
    # 5...Qe7 sets nothing up on f2.
    one = qd4(move_uci="d8e7")
    assert all(c["id"] != "aim_mate" for c in h2.choices_for(one))


def test_the_reply_is_the_same_after_a_reload():
    one = qd4()
    payload = {"turn_id": h2.ASK, "said": "I was setting up mate on f2"}
    assert h2._reply(one, payload) == h2._reply(one, payload)


def test_what_he_typed_reaches_coach_memory_as_its_reading():
    """Section 18: a typed answer steers the next talk like a tapped one."""
    recorded = []

    async def record(db, user_id, topic, event, surface, **kw):
        recorded.append((event, kw.get("answer")))

    async def nothing(*a, **k):
        return None

    async def topic(*a, **k):
        return "piece_safety"

    was = (cr.record, cr.record_once, cr._ensure_discovered, cr.topic_for_move)
    cr.record, cr.record_once, cr._ensure_discovered, cr.topic_for_move = record, nothing, nothing, topic
    try:
        one = qd4()
        turns = h2.reply_turns(one, "", "I was setting up mate on f2")
        payload = {"conversation_id": h2.conversation_id(one), "turn_id": h2.ASK,
                   "said": "I was setting up mate on f2"}
        asyncio.run(cr.home_answered(None, "u1", payload, turns))
    finally:
        cr.record, cr.record_once, cr._ensure_discovered, cr.topic_for_move = was
    assert ("responded", "aim_mate") in recorded
    assert cr.answer_kind("aim_mate") == "intention"


# --------------------------------------------------------------------------
# Progress 2 asks the same question in one step: the reply is read too
# --------------------------------------------------------------------------
def test_progress_two_reads_what_he_typed_on_the_board():
    one = qd4()
    back = p2.words_back(one, "I was setting up mate on f2")
    assert back["read"] == "aim_mate"
    assert back["lines"][:2] == [
        "You are right. If they did nothing, Qxf2# would be checkmate.",
        "But it was their move first. Their knight on f3 could take your queen."]
    assert h2.HEARD_TYPED not in back["lines"]
    missed = p2.words_back(one, "I did not see the knight")
    assert missed["lines"][0] == h2.HEARD["missed"]
    assert missed["lines"][1] == "Their knight on f3 could take your queen."


def test_progress_two_sends_the_move_with_its_question_and_saves_the_reading():
    saved = {}

    class Coll:
        async def update_one(self, query, update, upsert=False):
            saved.update(update["$set"])

        async def find_one(self, query, projection=None):
            return {"evidence_class": "x"}

    class Db:
        reflection_sessions = Coll()
        users = Coll()

    async def evidence(db, user_id):
        return "unknown"

    import services.coaching_conversation_runtime as rt
    was = rt._evidence_class
    rt._evidence_class = evidence
    try:
        out = asyncio.run(p2.save_said(Db(), "u1", "q1", "What were you looking at?",
                                       "I was setting up mate on f2", one=qd4()))
    finally:
        rt._evidence_class = was
    assert out["reply"][0].startswith("You are right.")
    assert saved["coaching"]["read"] == "aim_mate"
    assert saved["coaching"]["position_fen"] == FEN


# --------------------------------------------------------------------------
# Progress 2 keeps his answer after a reload (tester report 14 Dec, item 3)
# --------------------------------------------------------------------------
def _kept(doc):
    class Coll:
        def __init__(self):
            self.queries = []

        async def find_one(self, query, projection=None):
            self.queries.append(query)
            return doc

    class Db:
        reflection_sessions = Coll()

    return Db()


def _story():
    one = qd4()
    return {"show": one["id"], "moments": {one["id"]: one},
            "ask": {"id": f"progress_2_{one['id']}_Qd4", "question": "What were you looking at?",
                    "reply": ["The habit."], "game_id": "gq", "ply": 10}}


def test_progress_two_keeps_his_answer_and_reads_it_again_on_reload():
    out = _story()
    db = _kept({"answer": "I was setting up mate on f2", "coaching": {"position_fen": FEN}})
    asyncio.run(p2.keep_answer(db, "u1", out))
    assert db.reflection_sessions.queries == [
        {"reflection_id": f"progress_2_typed_{out['ask']['id']}_u1", "user_id": "u1"}]
    kept = out["ask"]["answered"]
    assert kept["said"] == "I was setting up mate on f2"
    assert kept["reply"] == p2.words_back(qd4(), "I was setting up mate on f2")["lines"]


def test_progress_two_shows_no_answer_from_another_position_or_none_at_all():
    out = _story()
    asyncio.run(p2.keep_answer(_kept({"answer": "x", "coaching": {"position_fen": "8/8/8/8/8/8/8/K6k w - - 0 1"}}),
                               "u1", out))
    assert "answered" not in out["ask"]
    asyncio.run(p2.keep_answer(_kept(None), "u1", out))
    assert "answered" not in out["ask"]
