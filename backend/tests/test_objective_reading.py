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
# S11 journey, 17 Dec (9G item 6): the first version cited only the coach
# file's old moments. Now the new games' own moves are read.
def _games(db, ids, colour="white"):
    for i, gid in enumerate(ids):
        db.games.docs.append({"user_id": UID, "game_id": gid, "is_analyzed": True, "platform": "lichess",
                              "rated": True, "user_color": colour, "played_at_utc": T0 - timedelta(days=i),
                              "analyzed_at": T0 - timedelta(days=i)})


def _miss(db, gid, move, pattern, cp=300, colour="white"):
    db.move_observations.docs.append({"user_id": UID, "game_id": gid, "move_number": move, "color": colour,
                                      "ply": move * 2 - (0 if colour == "white" else 1),
                                      "missed_pattern": pattern, "cp_loss": cp})


GAMES = ["N1", "N2", "O1", "O2", "O3", "O4"]          # newest first; N = new since his last visit


@pytest.mark.asyncio
async def test_new_games_are_read_from_their_own_moves_not_the_files_old_ones():
    db = _DB()
    _set_file(db, _file([_moment("O1", 32), _moment("O2", 20)]))
    _games(db, GAMES)
    _miss(db, "N1", 15, "missed_tactic", cp=500)
    _miss(db, "N1", 22, "missed_tactic", cp=200)          # the worst per game is the one cited
    _miss(db, "O1", 32, "missed_tactic")                  # an old game: not cited
    log = await orr.read_new_games(db, UID, now=T0, game_ids=["N1", "N2"])
    assert log["proposed"] == ["missed_tactic"]
    obj = await _obj(db, "missed_tactic")
    assert obj["status"] == "suspected" and obj["proposed_by"] == "ai_reading"
    assert [r["id"] for r in obj["evidence"]] == ["N1:m15w"]
    assert obj["what_to_do"] == "Before every move, look at every check you can give."


@pytest.mark.asyncio
async def test_new_games_can_point_past_the_top_habit():
    db = _DB()
    _set_file(db, _file([_moment("O1", 32)]))
    _games(db, GAMES)
    _miss(db, "N1", 9, "piece_safety")
    _miss(db, "N2", 14, "piece_safety")
    _miss(db, "N2", 30, "endgame_technique")              # one new game only: not enough for a new topic
    log = await orr.read_new_games(db, UID, now=T0, game_ids=["N1", "N2"])
    assert log["proposed"] == ["piece_safety"]
    assert log["not_enough"] == [{"topic_key": "endgame_technique", "games": 1}]
    obj = await _obj(db, "piece_safety")
    assert [r["id"] for r in obj["evidence"]] == ["N1:m9w", "N2:m14w"] and obj["what_to_do"] is None
    assert await _obj(db, "missed_tactic") is None        # the habit, not in the new games: nothing


@pytest.mark.asyncio
async def test_a_suspected_objective_gets_the_new_moves():
    db = _DB()
    _set_file(db, _file([]))
    _games(db, GAMES)
    await co.write_objective(db, UID, "missed_tactic", strand="repair", status="suspected", kind="does_not_notice",
                             words={"title": "Spotting what you can win"}, proposed_by="coach_pass",
                             evidence=[{"kind": "game_move", "id": "O1:m32"}], now=T0)
    _miss(db, "N1", 15, "missed_tactic")
    log = await orr.read_new_games(db, UID, now=T0, game_ids=["N1"])
    assert log["evidence_added"] == [{"topic_key": "missed_tactic", "added": 1}] and log["proposed"] == []
    assert [r["id"] for r in (await _obj(db, "missed_tactic"))["evidence"]] == ["O1:m32w", "N1:m15w"]


@pytest.mark.asyncio
async def test_new_games_never_touch_a_seen_objective():
    db = _DB()
    _set_file(db, _file([]))
    _games(db, GAMES)
    await co.write_objective(db, UID, "missed_tactic", strand="repair", status="seen", kind="does_not_notice",
                             words={"title": "Spotting what you can win"}, proposed_by="coach_pass",
                             evidence=[{"kind": "game_move", "id": "O1:m30"}], now=T0)
    _miss(db, "N1", 15, "missed_tactic")
    log = await orr.read_new_games(db, UID, now=T0, game_ids=["N1"])
    assert log["left_alone"] == ["missed_tactic"]
    assert (await _obj(db, "missed_tactic"))["status"] == "seen"


@pytest.mark.asyncio
async def test_a_dropped_objective_comes_back_on_new_moves():
    db = _DB()
    _set_file(db, _file([]))
    _games(db, GAMES)
    _miss(db, "N2", 15, "missed_tactic")
    await orr.read_new_games(db, UID, now=T0, game_ids=["N2"])
    await cr.record(db, UID, "missed_tactic", "objective_dropped", "objectives", now=T0 + timedelta(days=1),
                    strand="repair", kind="does_not_notice")
    assert (await orr.read_new_games(db, UID, now=T0 + timedelta(days=2), game_ids=[]))["proposed"] == []
    _miss(db, "N1", 40, "missed_tactic")
    log = await orr.read_new_games(db, UID, now=T0 + timedelta(days=3), game_ids=["N1"])
    assert log["proposed"] == ["missed_tactic"]
    obj = await _obj(db, "missed_tactic")
    assert obj["status"] == "suspected" and [r["id"] for r in obj["evidence"]] == ["N1:m40w"]


@pytest.mark.asyncio
async def test_a_refused_reading_is_logged_not_written():
    db = _DB()
    _set_file(db, _file([], rule="Look for the mate in two."))
    _games(db, GAMES)
    _miss(db, "N1", 15, "missed_tactic")
    log = await orr.read_new_games(db, UID, now=T0, game_ids=["N1"])
    assert log["proposed"] == [] and log["refused"] and "mate" in log["refused"][0]["why"]
    assert await _obj(db, "missed_tactic") is None


# ------------------------------------------------------------ one id for a move (9G item 9)
@pytest.mark.asyncio
async def test_every_move_id_is_written_as_move_number_and_colour():
    db = _DB()
    _games(db, ["G-1", "G-2", "G-3"], colour="black")
    _miss(db, "G-2", 19, "missed_tactic", colour="black")       # its own ply is 37 (swapped: Black 2N-1)
    obj = await co.write_objective(
        db, UID, "missed_tactic", strand="repair", status="seen", kind="does_not_notice",
        words={"title": "Spotting what you can win"}, proposed_by="coach_pass", now=T0,
        evidence=[{"kind": "game_move", "id": "G-1:m32"},       # a move number
                  {"kind": "game_move", "id": "G-2:37"},        # a coach-memory ply
                  {"kind": "game_move", "id": "G-3:m5b"},       # already one form
                  {"kind": "game_move", "id": "G-9:12"}])       # not stored anywhere: kept, not guessed
    assert [r["id"] for r in obj["evidence"]] == ["G-1:m32b", "G-2:m19b", "G-3:m5b", "G-9:12"]


@pytest.mark.asyncio
async def test_the_same_move_as_a_ply_and_as_a_move_number_is_one_move():
    db = _DB()
    _games(db, ["G-2"], colour="black")
    _miss(db, "G-2", 19, "missed_tactic", colour="black")
    await co.write_objective(db, UID, "missed_tactic", strand="repair", status="suspected", kind="does_not_notice",
                             words={"title": "Spotting what you can win"}, proposed_by="coach_pass", now=T0,
                             evidence=[{"kind": "game_move", "id": "G-2:m19"}])
    assert await co.add_evidence(db, UID, "missed_tactic", [{"kind": "game_move", "id": "G-2:37"}]) == 0
    assert [r["id"] for r in (await _obj(db, "missed_tactic"))["evidence"]] == ["G-2:m19b"]


# ------------------------------------------------------------ the clock record over the words (9G item 9)
@pytest.mark.asyncio
async def test_the_clock_record_wins_over_i_had_forty_seconds():
    """S11, G-S11-02 move 37: "I saw it but I had 40 seconds left", and the
    stored clock shows 319 seconds on that move."""
    db = _DB()
    _games(db, ["G-2"], colour="black")
    _miss(db, "G-2", 19, "missed_tactic", colour="black")
    db.move_observations.docs[-1].update(time_left_seconds=319, time_flag=None)
    await co.write_objective(db, UID, "missed_tactic", strand="repair", status="suspected", kind="does_not_notice",
                             words={"title": "Spotting what you can win"}, proposed_by="ai_reading", now=T0)
    out = await orr.read_explanation(db, UID, "missed_tactic", "G-2", 37, answer="time",
                                     said="I saw it but I had 40 seconds left.", now=T0 + timedelta(hours=1))
    assert out["code"] == "clock" and out["clock_record"] == "disagrees"
    assert out["kind_changed"] == [] and out["proposed"] == []
    obj = await _obj(db, "missed_tactic")
    assert obj["kind"] == "does_not_notice" and [r["id"] for r in obj["evidence"]] == ["G-2:m19b"]
    assert await _obj(db, "time_management") is None


@pytest.mark.asyncio
async def test_a_clock_that_backs_him_still_moves_the_kind():
    db = _DB()
    _games(db, ["G-2"], colour="black")
    _miss(db, "G-2", 19, "missed_tactic", colour="black")
    db.move_observations.docs[-1].update(time_left_seconds=12)
    await co.write_objective(db, UID, "missed_tactic", strand="repair", status="suspected", kind="does_not_notice",
                             words={"title": "Spotting what you can win"}, proposed_by="ai_reading", now=T0)
    out = await orr.read_explanation(db, UID, "missed_tactic", "G-2", 37, answer="time",
                                     said="I saw it but I had 10 seconds left.", now=T0 + timedelta(hours=1))
    assert out["clock_record"] == "backs"
    assert out["kind_changed"] == [{"topic_key": "missed_tactic", "from": "does_not_notice", "to": "does_not_apply"}]
    assert [r["id"] for r in (await _obj(db, "time_management"))["evidence"]] == ["G-2:m19b"]


def test_the_talk_says_the_clock_had_time_and_never_offers_i_did_not_see_after_i_saw_it():
    from services import home_two_student as h2
    from tests.test_home_two_typed_answers import qd4
    said = "I saw it but I had 40 seconds left."
    one = qd4(time_left_seconds=319)
    assert h2.clock_backs_time(one["clock"]) is False
    ask = h2.follow_up(one, "time", said)
    assert ask["text"] == f"{h2.CLOCK_SAYS_OTHERWISE} {h2.FOLLOW_ASK}"
    assert not [c for c in ask["choices"] if c["id"] in h2.DID_NOT_SEE_IDS]
    assert not [c for c in ask["choices"] if c["label"].startswith("I did not see")]
    # Without "I saw it", the board's "did not see" answers stay.
    assert [c for c in h2.follow_up(one, "time", "I felt rushed")["choices"] if c["id"] in h2.DID_NOT_SEE_IDS]
    # A clock that backs him: the clock question, as before.
    low = qd4(time_left_seconds=12, time_flag="time_pressure_blunder")
    assert h2.follow_up(low, "time", said)["text"] == h2.FOLLOW_CLOCK_ASK
    # No clock record: nothing to set against his words.
    assert h2.clock_backs_time(qd4()["clock"]) is None


def test_the_reply_to_his_words_passes_them_to_the_follow_up():
    from services import home_two_student as h2
    from tests.test_home_two_typed_answers import qd4
    turns = h2.reply_turns(qd4(time_left_seconds=319), "", "I saw it but I had 40 seconds left.")
    assert turns[0]["read"] == "time"
    assert turns[-1]["text"].startswith(h2.CLOCK_SAYS_OTHERWISE)


# ------------------------------------------------------------ Home 2 and good news with no miss (9G item 8)
def test_good_news_with_no_miss_logs_the_true_reason(monkeypatch, caplog):
    """D4: threats 28 of 28 handled, so follow_up_applied had no miss in
    `also`; Home 2 talks only about the miss. That is not a move it lost."""
    import asyncio
    import logging
    from services import home_two_student as h2

    async def nxt(db, uid, write=True, tz_name=None):
        return {"pick": "follow_up_applied", "moment": {"game_id": "N1", "ply": 30}, "also": None,
                "topic": {"key": "opponent_threats"}}
    monkeypatch.setattr(cr, "next_conversation", nxt)
    with caplog.at_level(logging.INFO, logger=h2.logger.name):
        out = asyncio.run(h2.talk(_DB(), UID, with_day=True))
    assert out["day"] is True
    assert "picked move not found" not in caplog.text
    assert "has no miss to talk about" in caplog.text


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
