"""9C phase 2: the coach's reading changes objectives (objective_reading).

(a) new games propose a SUSPECTED objective or add evidence; (b) his own
explanation of a move changes the kind ("I saw it but had 40 seconds") or
keeps it ("I didn't see it"). Nothing here may write seen.
"""
from datetime import timedelta

import pytest

from services import coaching_objective as co
from services import coaching_relationship as cr
from services import objective_reading as orr
from tests.test_coaching_relationship_read import T0, UID
from tests.test_objectives_picker import _DB


def _moment(game, move):
    return {"game_id": game, "move_number": move, "san": "Bd7", "kind": "missed_tactic"}


def _file(moments, rule="Before every move, look at every check you can give."):
    return {"user_id": UID, "habit": {"label": "Missing checks", "rule": rule, "kind": "missed_tactic",
                                      "practice_key": "missed_tactic", "moments": moments,
                                      "measured": {"moments": len(moments)}}}


def _set_file(db, doc):
    """The fake collection has no insert: the coach file is one document."""
    db.player_coach_files.docs[:] = [doc]


async def _obj(db, topic):
    return co.objective_of(await db[cr.COLLECTION].find_one({"user_id": UID, "topic_key": topic}) or {})


# ---------------------------------------------------------------- the words
@pytest.mark.parametrize("answer,said,want", [
    ("aim_check", "I saw the check but had 40 seconds", "clock"),     # said_on_board read it as a check claim
    (None, "i knew it, the clock was running out", "clock"),
    ("clock_low", "", "clock"),
    ("time", "I felt rushed", "clock"),
    ("missed", "I didn't see it", "did_not_see"),
    ("aim_take", "I wanted to take the pawn", None),
    (None, "I was rushed", None),            # no "I saw": the follow-up asks, the code decides
])
def test_explanation_codes(answer, said, want):
    assert orr.explanation_code(answer, said) == want


# ------------------------------------------------------------ (b) the explanation
@pytest.mark.asyncio
async def test_saw_it_but_the_clock_moves_the_kind_and_feeds_the_clock():
    db = _DB()
    await co.write_objective(db, UID, "missed_tactic", strand="repair", status="suspected", kind="does_not_know",
                             words={"title": "Spotting what you can win"}, proposed_by="coach_pass", now=T0)
    out = await orr.read_explanation(db, UID, "missed_tactic", "G-1", 61, answer="aim_check",
                                     said="I saw the check but had 40 seconds", now=T0 + timedelta(hours=1))
    assert out["code"] == "clock"
    assert out["kind_changed"] == [{"topic_key": "missed_tactic", "from": "does_not_know", "to": "does_not_apply"}]
    obj = await _obj(db, "missed_tactic")
    assert obj["kind"] == "does_not_apply" and obj["status"] == "suspected"
    assert {"kind": "game_move", "id": "G-1:61"} in obj["evidence"]
    clock = await _obj(db, "time_management")
    assert clock["status"] == "suspected" and clock["proposed_by"] == "ai_reading"
    assert clock["kind"] == "does_not_apply" and clock["evidence"] == [{"kind": "game_move", "id": "G-1:61"}]
    # The kind change is kept as history, with its surface.
    doc = await db[cr.COLLECTION].find_one({"user_id": UID, "topic_key": "missed_tactic"})
    assert [(e["type"], e.get("kind"), e["surface"]) for e in doc["events"]][-1] == \
        ("objective_suspected", "does_not_apply", "explanation")


@pytest.mark.asyncio
async def test_i_did_not_see_it_keeps_the_kind():
    db = _DB()
    await co.write_objective(db, UID, "missed_tactic", strand="repair", status="suspected", kind="does_not_know",
                             words={"title": "Spotting what you can win"}, proposed_by="coach_pass", now=T0)
    out = await orr.read_explanation(db, UID, "missed_tactic", "G-1", 61, answer="missed",
                                     said="I didn't see it", now=T0 + timedelta(hours=1))
    assert out["code"] == "did_not_see" and out["kind_changed"] == [] and out["proposed"] == []
    obj = await _obj(db, "missed_tactic")
    assert obj["kind"] == "does_not_know" and {"kind": "game_move", "id": "G-1:61"} in obj["evidence"]
    assert await _obj(db, "time_management") is None


@pytest.mark.asyncio
async def test_a_seen_objective_keeps_its_status_and_a_clock_one_gets_the_move():
    db = _DB()
    await co.write_objective(db, UID, "missed_tactic", strand="repair", status="seen", kind="does_not_notice",
                             words={"title": "Spotting what you can win"}, proposed_by="coach_pass",
                             evidence=[{"kind": "game_move", "id": "G-9:30"}], now=T0)
    await co.write_objective(db, UID, "time_management", strand="retain", status="suspected",
                             kind="does_not_apply", words={"title": "Using your clock"},
                             proposed_by="coach_pass", now=T0)
    out = await orr.read_explanation(db, UID, "missed_tactic", "G-1", 61, answer="clock_low", now=T0)
    assert (await _obj(db, "missed_tactic"))["status"] == "seen"
    assert out["proposed"] == [] and "time_management" in out["evidence_added"]


@pytest.mark.asyncio
async def test_words_no_code_reads_go_to_the_model_which_only_returns_a_code():
    db = _DB()
    await co.write_objective(db, UID, "missed_tactic", strand="repair", status="suspected", kind="does_not_know",
                             words={"title": "Spotting what you can win"}, proposed_by="coach_pass", now=T0)
    asked = []

    async def model(said):
        asked.append(said)
        return "clock"
    out = await orr.read_explanation(db, UID, "missed_tactic", "G-1", 61, answer="unread",
                                     said="honestly I was panicking with my flag hanging", now=T0,
                                     classify=model)
    assert asked and out["code"] == "clock"

    async def junk(said):
        return "Play Qxf7 mate"
    out = await orr.read_explanation(db, UID, "missed_tactic", "G-1", 62, answer="unread",
                                     said="something else", now=T0, classify=junk)
    assert out["code"] == "Play Qxf7 mate" and out["kind_changed"] == [] and out["evidence_added"] == []


@pytest.mark.asyncio
async def test_the_model_is_not_called_without_a_key(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert await orr.llm_explanation_code("I saw it but the clock") is None


# ------------------------------------------------------------ (a) new games
@pytest.mark.asyncio
async def test_new_games_propose_a_suspected_objective_then_add_evidence():
    db = _DB()
    _set_file(db, _file([_moment("G-1", 32), _moment("G-2", 20)]))
    log = await orr.read_new_games(db, UID, now=T0)
    assert log["proposed"] == ["missed_tactic"]
    obj = await _obj(db, "missed_tactic")
    assert obj["status"] == "suspected" and obj["proposed_by"] == "ai_reading"
    assert [r["id"] for r in obj["evidence"]] == ["G-1:m32", "G-2:m20"]
    _set_file(db, _file([_moment("G-3", 11), _moment("G-1", 32)]))
    log = await orr.read_new_games(db, UID, now=T0 + timedelta(days=1))
    assert log["evidence_added"] == [{"topic_key": "missed_tactic", "added": 1}] and log["proposed"] == []


@pytest.mark.asyncio
async def test_new_games_never_touch_a_seen_objective():
    db = _DB()
    _set_file(db, _file([_moment("G-1", 32)]))
    await co.write_objective(db, UID, "missed_tactic", strand="repair", status="seen", kind="does_not_notice",
                             words={"title": "Spotting what you can win"}, proposed_by="coach_pass",
                             evidence=[{"kind": "game_move", "id": "G-9:m30"}], now=T0)
    log = await orr.read_new_games(db, UID, now=T0)
    assert log["left_alone"] == ["missed_tactic"]
    assert (await _obj(db, "missed_tactic"))["status"] == "seen"


@pytest.mark.asyncio
async def test_a_dropped_objective_comes_back_only_on_new_moves():
    db = _DB()
    _set_file(db, _file([_moment("G-1", 32)]))
    await orr.read_new_games(db, UID, now=T0)
    await cr.record(db, UID, "missed_tactic", "objective_dropped", "objectives", now=T0 + timedelta(days=1),
                    strand="repair", kind="does_not_notice")
    log = await orr.read_new_games(db, UID, now=T0 + timedelta(days=2))
    assert log["left_alone"] == ["missed_tactic"]
    _set_file(db, _file([_moment("G-4", 40), _moment("G-1", 32)]))
    log = await orr.read_new_games(db, UID, now=T0 + timedelta(days=3))
    assert log["proposed"] == ["missed_tactic"]
    obj = await _obj(db, "missed_tactic")
    assert obj["status"] == "suspected" and [r["id"] for r in obj["evidence"]] == ["G-4:m40"]


@pytest.mark.asyncio
async def test_a_refused_reading_is_logged_not_written():
    db = _DB()
    _set_file(db, _file([_moment("G-1", 32)], rule="Look for the mate in two."))
    log = await orr.read_new_games(db, UID, now=T0)
    assert log["proposed"] == [] and log["refused"] and "mate" in log["refused"][0]["why"]
    assert await _obj(db, "missed_tactic") is None


# ------------------------------------------------------------ the switch
def test_the_ai_reading_is_off_unless_switched_on(monkeypatch):
    monkeypatch.delenv(orr.AI_READING_FLAG, raising=False)
    assert orr.ai_reading_enabled() is False
    for on in ("true", "1", "on"):
        monkeypatch.setenv(orr.AI_READING_FLAG, on)
        assert orr.ai_reading_enabled() is True
    monkeypatch.setenv(orr.AI_READING_FLAG, "false")
    assert orr.ai_reading_enabled() is False


def test_next_conversation_reads_new_games_only_when_switched_on():
    """Source check: the call sits behind the flag and a student's own visit
    (write) with new games."""
    import inspect
    src = inspect.getsource(cr.next_conversation)
    at = src.index("read_new_games(db")
    assert "if ai_reading_enabled():" in src[src.rindex("if write and new:", 0, at):at]
