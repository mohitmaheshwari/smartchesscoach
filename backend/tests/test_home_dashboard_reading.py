"""The Home dashboard speaks from the whole-game reading (coach_reading.py),
behind COACH_READING_CARD, and the reading proposes the week's lead through
write_objective (coordinator, 22 Dec)."""
import asyncio
import os
import sys
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from fastapi import HTTPException  # noqa: E402

from routes import home_dashboard as route  # noqa: E402
from services import coach_reading as cr_read  # noqa: E402
from services import coaching_objective as co  # noqa: E402
from services import coaching_relationship as cr  # noqa: E402
from services import home_dashboard as hd  # noqa: E402
from tests.test_coaching_relationship_read import T0, UID  # noqa: E402
from tests.test_objectives_picker import _DB  # noqa: E402

TODAY = {"topic_key": "piece_safety", "what_to_do": "Check what your move leaves undefended.",
         "title": "Keeping your pieces safe", "since": None, "chosen_from": "focus"}

TALK = {"say": ["You attack well and fast.", "But you sometimes move before checking what they threaten.",
                "Here is what I mean."],
        "note": "You are White. They just moved their knight.",
        "question": "What did that move change?",
        "if_good": "Yes. In the game you moved on, and it cost you the bishop.",
        "if_not": "Look at what their last move attacks.",
        "takeaway": "What did their last move change?"}
READ = {"connection": "They attack fast, and that is also why they miss threats.",
        "letter": "I have read ten of your games.", "talk": TALK, "game_id": "G1",
        "fen_before": "r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3",
        "side": "white", "played_san": "Bc4", "played_uci": "f1c4", "idea": "check their threat",
        "move_number": 3, "item_id": "G1:m3w", "lesson": "move"}
HABIT = {**READ, "lesson": "habit", "safe_moves": 3}
LEAD_COACH = {"headline": "Let’s work on keeping your pieces safe.", "body": "B",
              "focus": {"title": "Keeping your pieces safe", "status": "Working on it", "line": None}}


# ---------------------------------------------------------------- the switch
@pytest.mark.parametrize("value,user,on", [
    ("", "u1", False), ("0", "u1", False), ("1", "u1", True), ("*", "u2", True),
    ("u1, u3", "u1", True), ("u1,u3", "u2", False)])
def test_the_switch_defaults_off_and_names_students(monkeypatch, value, user, on):
    monkeypatch.setenv(hd.READING_ENV, value)
    assert hd.reading_card_on(user) is on


def test_the_switch_unset_is_off(monkeypatch):
    monkeypatch.delenv(hd.READING_ENV, raising=False)
    assert hd.reading_card_on("u1") is False


def test_switch_off_never_reads_the_reading(monkeypatch):
    monkeypatch.setenv(hd.READING_ENV, "0")

    async def boom(*a, **k):
        raise AssertionError("read while off")

    monkeypatch.setattr(cr_read, "coach_reading_for", boom)
    assert asyncio.run(hd.whole_game_reading(None, "u1")) is None


# ---------------------------------------------------------------- the page
def _page_with(monkeypatch, read):
    async def page(db, user, tz, store=True, surface="home_3", present_talk=True):
        return {"today": {"state": "ready"}}

    async def nothing(*a, **k):
        return None

    async def none_watched(*a, **k):
        return []

    async def lead(*a, **k):
        return {"title": "Keeping your pieces safe", "what_to_do": "Check what your move leaves undefended.",
                "status": "seen"}

    async def reading(*a, **k):
        return read

    monkeypatch.setattr(hd.home_three, "page", page)
    monkeypatch.setattr(hd, "clock_line", nothing)
    monkeypatch.setattr(hd, "watchlist", none_watched)
    monkeypatch.setattr(hd, "_lead", lead)
    monkeypatch.setattr(hd, "whole_game_reading", reading)
    return asyncio.run(hd.page(None, {"user_id": "u1"}, "Asia/Kolkata"))


def test_no_reading_leaves_the_card_as_it_was(monkeypatch):
    out = _page_with(monkeypatch, None)
    assert "reading" not in out
    assert out["coach"]["headline"].startswith("Let")
    assert "source" not in out["coach"]


def test_a_reading_is_the_coachs_voice_and_the_focus_stays_the_leads(monkeypatch):
    out = _page_with(monkeypatch, READ)
    assert out["coach"]["source"] == "reading"
    assert out["coach"]["headline"] == "You attack well and fast."
    assert out["coach"]["body"] == ("But you sometimes move before checking what they threaten. "
                                    "Here is what I mean.")
    assert out["coach"]["focus"]["title"] == "Keeping your pieces safe"
    assert out["reading"]["fen"] == READ["fen_before"]
    assert out["reading"]["orientation"] == "white"
    assert out["reading"]["question"] == "What did that move change?"


def test_the_page_never_carries_the_answer(monkeypatch):
    """What the coach says after he moves is fetched after he moves."""
    view = _page_with(monkeypatch, READ)["reading"]
    flat = repr(view)
    for key in ("if_good", "if_not", "takeaway"):
        assert TALK[key] not in flat
    assert "Bc4" not in flat


def test_a_reading_with_nothing_to_say_keeps_the_leads_card():
    assert hd.coach_from_reading({"talk": {"say": []}}, LEAD_COACH) == LEAD_COACH


# ------------------------------------------------------------- his answer
def test_a_good_move_first_time_gets_if_good_and_the_takeaway():
    out = hd.answer_words(READ, {"tier": "best", "say": "Well found!", "best_san": "d4"}, 1)
    assert out == {"good": True, "done": True, "say": TALK["if_good"], "check": "Well found!",
                   "takeaway": TALK["takeaway"]}


def test_a_wrong_first_try_gets_the_hint_and_one_more_try():
    out = hd.answer_words(READ, {"tier": "mistake", "say": "There is a much stronger move.",
                                 "best_san": "d4"}, 1)
    assert out["good"] is False and out["done"] is False
    assert out["say"] == TALK["if_not"]
    assert "takeaway" not in out and "best_san" not in out


def test_a_wrong_second_try_shows_the_better_move():
    out = hd.answer_words(READ, {"tier": "playable", "say": "x", "best_san": "d4"}, 2)
    assert out["done"] is True and out["best_san"] == "d4" and out["takeaway"] == TALK["takeaway"]


def test_a_good_tier_counts_as_good():
    assert hd.answer_words(READ, {"tier": "good"}, 1)["good"] is True


# A habit lesson (coordinator, 22 Dec): the engine judges only that the move
# is safe; nothing praises a reason nobody checked.
def test_a_habit_lesson_asks_for_his_question_first(monkeypatch):
    view = hd.reading_view(HABIT)
    assert view["lesson"] == "habit" and view["ask"] == hd.HABIT_ASK
    assert hd.reading_view(READ)["ask"] is None


def test_a_card_asks_one_question_only():
    """Habit: our ask, not the model's question. Move: the model's question."""
    assert hd.reading_view(HABIT)["question"] is None
    assert TALK["question"] not in repr(hd.reading_view(HABIT))
    assert hd.reading_view(READ)["question"] == TALK["question"]


def test_a_reading_that_does_not_say_is_a_habit_when_there_is_choice():
    assert hd.lesson_of({**READ, "lesson": None, "safe_moves": 3}) == "habit"
    assert hd.lesson_of({**READ, "lesson": "tactic", "safe_moves": 5}) == "habit"


# A habit lesson only where there is real choice (coordinator, 23 Dec).
@pytest.mark.parametrize("safe", [None, 0, 1, 2, "x"])
def test_a_habit_with_fewer_than_three_safe_moves_runs_as_a_move_lesson(safe):
    read = {**READ, "lesson": "habit", "safe_moves": safe}
    assert hd.lesson_of(read) == "move"
    view = hd.reading_view(read)
    assert view["ask"] is None and view["question"] == TALK["question"]
    out = hd.answer_words(read, {"tier": "best", "say": "s"}, 1)
    assert out["say"] == TALK["if_good"]
    out = hd.answer_words(read, {"tier": "playable", "say": "s", "best_san": "d4"}, 1)
    assert out["good"] is False and out["say"] == TALK["if_not"]


def test_a_reading_saved_without_a_count_is_a_move_lesson():
    read = {k: v for k, v in HABIT.items() if k != "safe_moves"}
    assert hd.lesson_of(read) == "move"


def test_the_count_is_stored_on_the_moment_and_read_back():
    moment = {"fen_before": "8/8/8/8/8/8/8/K6k w - - 0 1"}
    asyncio.run(cr_read.add_safe_moves(moment, lambda fen: 2))
    assert moment["safe_moves"] == 2

    def broken(fen):
        raise RuntimeError("no engine")
    other = {"fen_before": "x"}
    asyncio.run(cr_read.add_safe_moves(other, broken))
    asyncio.run(cr_read.add_safe_moves({"fen_before": "x"}, None))
    assert "safe_moves" not in other


GAME8_MOVE22 = "r3r1k1/1pp2pp1/1p5p/4pPn1/P1Bn2Pq/3P3P/1P1B1PK1/R2Q1R2 w - - 4 22"


def _engine_path():
    import shutil
    # CHESSGURU_TEST_STOCKFISH is what the full-suite runner (be.sh) sets.
    path = (os.environ.get("STOCKFISH_PATH") or os.environ.get("CHESSGURU_TEST_STOCKFISH")
            or shutil.which("stockfish"))
    return path if path and os.path.exists(path) else None


@pytest.mark.skipif(_engine_path() is None, reason="needs Stockfish (STOCKFISH_PATH or CHESSGURU_TEST_STOCKFISH)")
def test_game_8_move_22_has_too_few_safe_moves_for_a_habit():
    """Trial 6's lesson. At the judge's depth only Bxg5 and Rh1 come close,
    so the card must run it as a move lesson."""
    n = hd.safe_move_counter(_engine_path())(GAME8_MOVE22)
    assert n < hd.HABIT_MIN_SAFE
    assert hd.lesson_of({**HABIT, "safe_moves": n}) == "move"


@pytest.mark.skipif(_engine_path() is None, reason="needs Stockfish (STOCKFISH_PATH or CHESSGURU_TEST_STOCKFISH)")
def test_a_quiet_opening_position_has_choice():
    start = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
    assert hd.safe_move_counter(_engine_path())(start) >= hd.HABIT_MIN_SAFE


def test_a_safe_move_in_a_habit_lesson_is_called_safe_and_never_praised():
    out = hd.answer_words(HABIT, {"tier": "playable", "say": "Rd8 is playable, but there is a stronger move.",
                                  "best_san": "Ke7"}, 1, "  What does their knight threaten? ")
    assert out["good"] is True and out["done"] is True
    assert out["say"] == hd.HABIT_SAFE
    assert TALK["if_good"] not in repr(out)
    assert out["your_question"] == "What does their knight threaten?"
    assert out["takeaway"] == TALK["takeaway"] and "best_san" not in out


def test_a_mistake_in_a_habit_lesson_gets_the_hint_then_the_better_move():
    judged = {"tier": "mistake", "say": "There is a much stronger move than Bxf3+ here.", "best_san": "Ke7"}
    first = hd.answer_words(HABIT, judged, 1, "q")
    assert first["good"] is False and first["done"] is False and first["say"] == TALK["if_not"]
    second = hd.answer_words(HABIT, judged, 2, "q")
    assert second["done"] is True and second["best_san"] == "Ke7"


def test_the_route_says_404_without_a_reading(monkeypatch):
    async def none(*a, **k):
        return None

    monkeypatch.setattr(hd, "answer_reading", none)
    user = types.SimpleNamespace(user_id="u1")
    req = types.SimpleNamespace(state=types.SimpleNamespace(view_as=None))
    with pytest.raises(HTTPException) as err:
        asyncio.run(route.reading_answer(route.ReadingMove(san="d4"), req, user))
    assert err.value.status_code == 404


def test_view_as_keeps_nothing(monkeypatch):
    seen = {}

    async def answer(db, user_id, san, attempt, store=True, question=None):
        seen.update(store=store, attempt=attempt, question=question)
        return {"good": True}

    monkeypatch.setattr(hd, "answer_reading", answer)
    user = types.SimpleNamespace(user_id="u1")
    req = types.SimpleNamespace(state=types.SimpleNamespace(view_as="admin"))
    asyncio.run(route.reading_answer(route.ReadingMove(san="d4", attempt=7, question="What do they threaten?"),
                                     req, user))
    assert seen == {"store": False, "attempt": 2, "question": "What do they threaten?"}


# ------------------------------------------------- the reading sets the lead
STORED = {"moment": {"game_id": "G1", "move_number": 3, "side": "white", "fen_before": READ["fen_before"],
                     "played_san": "Bc4", "idea": "check their threat"},
          "teach_first": {"idea": "check what their last move changed", "game": 1, "move": 3},
          "talk": TALK}


def test_the_moment_is_a_game_move_id_in_the_one_form():
    assert cr_read.move_item_id(STORED["moment"]) == "G1:m3w"
    assert cr_read.move_item_id({**STORED["moment"], "side": "black"}) == "G1:m3b"
    assert cr_read.move_item_id({"game_id": "G1"}) is None


def test_the_topic_is_a_need_named_by_the_idea():
    assert cr_read.need_topic("Check what their last move changed!") == "need:check_what_their_last_move_changed"
    assert cr_read.need_topic("  ") is None
    assert cr.valid_topic(cr_read.need_topic("x" * 200))


@pytest.mark.asyncio
async def test_the_reading_proposes_a_suspected_lead_that_leads():
    db = _DB()
    topic = await cr_read.lead_from_reading(db, UID, STORED, now=T0)
    assert topic == "need:check_what_their_last_move_changed"
    topics = await cr.read_topics(db, UID)
    obj = co.objective_of(next(d for d in topics if d["topic_key"] == topic))
    assert obj["status"] == "suspected" and obj["proposed_by"] == "ai_reading" and obj["coach_lead"]
    assert obj["title"] == "Check what their last move changed"
    assert obj["what_to_do"] == "What did their last move change?"
    lead, change = co.choose_lead(TODAY, topics, T0)
    assert lead["topic_key"] == topic and lead["chosen_from"] == "coach_lead"
    assert lead["activity"]["kind"] == "checking_items"
    assert lead["activity"]["items"] == [{"id": "G1:m3w", "url": cr_read.READING_ITEM_URL}]
    assert change == {"topic_key": topic, "strand": "repair"}
    assert await cr_read.reading_topic(db, UID, "G1:m3w") == topic


@pytest.mark.asyncio
async def test_his_wrong_answer_confirms_it_and_the_lead_goes_back_to_today():
    """The stated limit: once answered, the item is not ready, and a seen
    objective with no teach pointer has nothing built, so today's answer
    leads again."""
    from services.answer_memory import record_answer

    db = _DB()
    topic = await cr_read.lead_from_reading(db, UID, STORED, now=T0)
    await record_answer(db, UID, topic, item_id="G1:m3w", correct=False, help_state="none",
                        surface=hd.SURFACE, ref_kind="game_move", now=T0)
    topics = await cr.read_topics(db, UID)
    obj = co.objective_of(next(d for d in topics if d["topic_key"] == topic))
    assert obj["status"] == "seen"
    lead, _ = co.choose_lead(TODAY, topics, T0)
    assert lead["topic_key"] == "piece_safety"


@pytest.mark.asyncio
async def test_his_good_answer_drops_it():
    from services.answer_memory import record_answer

    db = _DB()
    topic = await cr_read.lead_from_reading(db, UID, STORED, now=T0)
    await record_answer(db, UID, topic, item_id="G1:m3w", correct=True, help_state="none",
                        surface=hd.SURFACE, ref_kind="game_move", now=T0)
    obj = co.objective_of(next(d for d in await cr.read_topics(db, UID) if d["topic_key"] == topic))
    assert obj["status"] == "dropped"


@pytest.mark.asyncio
async def test_words_the_writer_refuses_fall_back_to_the_title_alone():
    db = _DB()
    reading = {**STORED, "talk": {**TALK, "takeaway": "Play Nxe5 next time."}}
    topic = await cr_read.lead_from_reading(db, UID, reading, now=T0)
    obj = co.objective_of(next(d for d in await cr.read_topics(db, UID) if d["topic_key"] == topic))
    assert obj["what_to_do"] in ("", None)


@pytest.mark.asyncio
async def test_nothing_to_propose_without_a_resolved_moment():
    assert await cr_read.lead_from_reading(_DB(), UID, {**STORED, "moment": None}, now=T0) is None


def test_the_title_is_the_whole_idea_or_says_it_was_cut():
    idea = "Before spending a long time calculating, name the one question that calculation must answer."
    got = cr_read.objective_words({"teach_first": {"idea": idea}, "talk": {}})[0]["title"]
    assert got == idea.rstrip(".")
    long = cr_read.objective_words({"teach_first": {"idea": "word " * 60}, "talk": {}})[0]["title"]
    assert long.endswith("\u2026") and len(long) <= cr_read.READING_TITLE_MAX + 1
