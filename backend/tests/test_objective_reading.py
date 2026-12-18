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
    row = {"user_id": UID, "game_id": gid, "move_number": move, "color": colour,
           "ply": move * 2 - (0 if colour == "white" else 1),
           "missed_pattern": pattern, "cp_loss": cp}
    if pattern == "king_safety":
        # A king miss is evidence only with a king subtype the board backs
        # (objective_reading.shows_the_king, R148 gate run 2).
        row["subtype"] = "king_in_center"
    db.move_observations.docs.append(row)


GAMES = ["N1", "N2", "O1", "O2", "O3", "O4"]          # newest first; N = new since his last visit


@pytest.mark.asyncio
async def test_new_games_are_read_from_their_own_moves_not_the_files_old_ones():
    db = _DB()
    _set_file(db, _file([_moment("O1", 32), _moment("O2", 20)]))
    _games(db, GAMES)
    _miss(db, "N1", 15, "piece_safety", cp=500)
    _miss(db, "N1", 22, "piece_safety", cp=200)           # the worst per game is the one cited
    _miss(db, "N2", 9, "piece_safety")
    _miss(db, "O1", 32, "piece_safety")                   # an old game: not cited
    log = await orr.read_new_games(db, UID, now=T0, game_ids=["N1", "N2"])
    assert log["proposed"] == ["piece_safety"]
    obj = await _obj(db, "piece_safety")
    assert obj["status"] == "suspected" and obj["proposed_by"] == "ai_reading"
    assert [r["id"] for r in obj["evidence"]] == ["N1:m15w", "N2:m9w"]


@pytest.mark.asyncio
async def test_f3_the_leads_topic_never_gets_a_second_objective():
    """Loop check F3: the lead (here today's answer, from the coach file's
    habit, with no stored objective) is missed_tactic; new misses on it are
    logged against the lead, never proposed as a second objective."""
    db = _DB()
    _set_file(db, _file([_moment("O1", 32)]))
    _games(db, GAMES)
    assert (await co.active_objective(db, UID))["topic_key"] == "missed_tactic"
    _miss(db, "N1", 15, "missed_tactic", cp=500)
    _miss(db, "N2", 22, "missed_tactic")
    log = await orr.read_new_games(db, UID, now=T0, game_ids=["N1", "N2"])
    assert log["proposed"] == [] and await _obj(db, "missed_tactic") is None
    assert log["on_lead"] == [{"topic_key": "missed_tactic", "held_by": "missed_tactic", "moves": 2, "added": 0}]


@pytest.mark.asyncio
async def test_f3_an_alias_of_the_leads_topic_adds_to_its_objective():
    """Their threats and king safety are one topic (_SAME_AS): with king
    safety as this week's step and a suspected king_safety objective, misses
    filed under opponent_threats are its evidence, not a new objective."""
    db = _DB()
    doc = _file([])
    doc["plan"] = {"steps": [{"key": "habit:gap:king_safety:x", "this_week": True, "title": "Your king"}]}
    _set_file(db, doc)
    _games(db, GAMES)
    await co.write_objective(db, UID, "king_safety", strand="repair", status="suspected", kind="does_not_notice",
                             words={"title": "Answering threats to your king"}, proposed_by="coach_pass",
                             now=T0 - timedelta(days=9))
    _miss(db, "N1", 15, "opponent_threats")
    _miss(db, "N2", 22, "opponent_threats")
    log = await orr.read_new_games(db, UID, now=T0, game_ids=["N1", "N2"])
    assert log["proposed"] == [] and await _obj(db, "opponent_threats") is None
    assert log["on_lead"] == [{"topic_key": "opponent_threats", "held_by": "king_safety", "moves": 2, "added": 2}]
    assert [r["id"] for r in (await _obj(db, "king_safety"))["evidence"]] == ["N1:m15w", "N2:m22w"]


@pytest.mark.asyncio
async def test_f3_this_weeks_plan_step_topic_is_not_proposed_again():
    db = _DB()
    doc = _file([])
    doc["plan"] = {"steps": [{"key": "habit:gap:piece_safety:destination_safety_exact", "this_week": True,
                              "title": "Keep your pieces safe"},
                             {"key": "habit:gap:king_safety:x", "title": "Later"}]}
    _set_file(db, doc)
    _games(db, GAMES)
    for gid in ("N1", "N2"):
        _miss(db, gid, 15, "piece_safety")
        _miss(db, gid, 30, "king_safety")
    log = await orr.read_new_games(db, UID, now=T0, game_ids=["N1", "N2"])
    assert log["proposed"] == ["king_safety"]                 # not this week's step: proposed
    assert [e["topic_key"] for e in log["on_lead"]] == ["piece_safety"]
    assert await _obj(db, "piece_safety") is None


@pytest.mark.asyncio
async def test_new_games_can_point_past_the_top_habit():
    db = _DB()
    _set_file(db, _file([_moment("O1", 32)]))
    _games(db, GAMES)
    _miss(db, "N1", 9, "piece_safety")
    _miss(db, "N2", 14, "piece_safety")
    _miss(db, "N2", 30, "king_safety")                    # one new game only: not enough for a new topic
    log = await orr.read_new_games(db, UID, now=T0, game_ids=["N1", "N2"])
    assert log["proposed"] == ["piece_safety"]
    assert log["not_enough"] == [{"topic_key": "king_safety", "games": 1}]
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
    _miss(db, "N2", 15, "piece_safety")
    _miss(db, "O1", 15, "piece_safety")
    assert (await orr.read_new_games(db, UID, now=T0, game_ids=["N2", "O1"]))["proposed"] == ["piece_safety"]
    await cr.record(db, UID, "piece_safety", "objective_dropped", "objectives", now=T0 + timedelta(days=1),
                    strand="repair", kind="does_not_notice")
    assert (await orr.read_new_games(db, UID, now=T0 + timedelta(days=2), game_ids=[]))["proposed"] == []
    # The worker re-reads a window of recent games: moves it already had
    # before the drop do not bring it back.
    _miss(db, "O2", 22, "piece_safety")
    again = await orr.read_new_games(db, UID, now=T0 + timedelta(days=2), game_ids=["N2", "O1", "O2"])
    assert again["proposed"] == [] and again["not_enough"][0]["dropped"]
    for gid in ("N1", "O3"):
        _miss(db, gid, 40, "piece_safety")
        next(g for g in db.games.docs if g["game_id"] == gid)["analyzed_at"] = T0 + timedelta(days=2)
    log = await orr.read_new_games(db, UID, now=T0 + timedelta(days=3), game_ids=["N1", "O3"])
    assert log["proposed"] == ["piece_safety"]
    obj = await _obj(db, "piece_safety")
    assert obj["status"] == "suspected" and [r["id"] for r in obj["evidence"]][-2:] == ["N1:m40w", "O3:m40w"]


@pytest.mark.asyncio
async def test_a_refused_reading_is_logged_not_written(monkeypatch):
    """The writer's checks still stand behind the reading: a title the board
    checker refuses is logged and nothing is written."""
    db = _DB()
    _set_file(db, _file([]))
    _games(db, GAMES)
    monkeypatch.setitem(co.OBJECTIVE_TITLES, "piece_safety", "Finding the mate in two")
    for gid in ("N1", "N2"):
        _miss(db, gid, 15, "piece_safety")
    log = await orr.read_new_games(db, UID, now=T0, game_ids=["N1", "N2"])
    assert log["proposed"] == [] and log["refused"] and "mate" in log["refused"][0]["why"]
    assert await _obj(db, "piece_safety") is None


@pytest.mark.asyncio
async def test_f2_a_topic_with_no_title_of_its_own_is_not_proposed():
    """Loop check F2: endgame_technique and opening_knowledge borrowed the
    habit's label ("Missing checkmates") and the checker refused them."""
    db = _DB()
    _set_file(db, _file([]))
    _games(db, GAMES)
    for gid in ("N1", "N2"):
        _miss(db, gid, 30, "endgame_technique")
        _miss(db, gid, 5, "opening_knowledge")
    assert co.objective_title("endgame_technique") is None and co.objective_title("opening_knowledge") is None
    log = await orr.read_new_games(db, UID, now=T0, game_ids=["N1", "N2"])
    assert log["proposed"] == []
    assert sorted(log["refused"], key=lambda r: r["topic_key"]) == [
        {"topic_key": "endgame_technique", "why": "no title of its own"},
        {"topic_key": "opening_knowledge", "why": "no title of its own"}]
    assert await _obj(db, "endgame_technique") is None and await _obj(db, "opening_knowledge") is None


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
    """Source check: the readings (read_for_visit) sit behind the flag and a
    student's own visit (write)."""
    import inspect
    src = inspect.getsource(cr.next_conversation)
    at = src.index("read_for_visit(db")
    gate = src.rindex("if ai_reading_enabled():", 0, at)
    assert src.rindex("if write:", 0, gate) < gate < at


# ---------------------------------------------- the coach reads every new game
# Mohit, 17 Dec (via the coordinator): review new games automatically, compare
# them with previous observations, lessons and explanations, see improvement
# as well as repeats, and never restart the training objective.
from datetime import datetime  # noqa: E402

from tests.test_objectives_picker import _ExistsColl  # noqa: E402


class _GamesColl(_ExistsColl):
    """The shared fake, plus {"field": {"$gte": t}} (the worker's window), on
    a datetime or an ISO string."""
    def find(self, query, projection=None):
        gte = {k: v["$gte"] for k, v in query.items() if isinstance(v, dict) and "$gte" in v}
        rest = {k: v for k, v in query.items() if k not in gte}
        cur = super().find(rest, projection)
        cur.docs = [d for d in cur.docs
                    if all(type(d.get(k)) is type(t) and d[k] >= t for k, t in gte.items())]
        return cur


def _window_db():
    db = _DB()
    db["games"] = _GamesColl()
    return db


def _before(gid, played, **kw):
    """The game as the worker's job found it, before this analysis."""
    return {"game_id": gid, "user_id": UID, "played_at_utc": played, "is_analyzed": False, **kw}


def _events(db):
    return sum(len(d.get("events") or []) for d in db[cr.COLLECTION].docs)


def _plans(db):
    return [repr(d.get("objective_plan")) for d in db[cr.COLLECTION].docs]


def _threat_row(gid, move, handled, colour="white", cp=10, graded=True):
    row = {"user_id": UID, "game_id": gid, "move_number": move, "color": colour,
           "ply": move * 2 - (0 if colour == "white" else 1), "cp_loss": cp,
           "responded_to_threat": handled, "ignored_opponent_threat": not handled}
    if graded:
        row["execution_quality"] = "good" if cp <= 50 else "blunder"
    return row


@pytest.mark.asyncio
async def test_1_the_worker_reads_a_finished_game_with_no_page_opened(monkeypatch):
    """When a game finishes analysis the coach reads it with his other recent
    games (the new-concern bar needs more than one), with no page opened.
    Reading it again writes nothing more; switched off, nothing at all."""
    monkeypatch.setenv(orr.AI_READING_FLAG, "true")
    db = _window_db()
    _set_file(db, _file([]))
    _games(db, GAMES)                         # analysed T0, T0-1d, ... T0-5d
    _miss(db, "N1", 20, "piece_safety")
    _miss(db, "N2", 31, "piece_safety")
    _miss(db, "O4", 12, "piece_safety")       # played 8 days before the read: not a new game
    next(g for g in db.games.docs if g["game_id"] == "O4")["played_at_utc"] = T0 - timedelta(days=8)
    log = await orr.read_after_analysis(db, UID, "N1", now=T0 + timedelta(hours=1),
                                        game=_before("N1", T0), job={"game_id": "N1"})
    assert log["proposed"] == ["piece_safety"]
    obj = await _obj(db, "piece_safety")
    assert obj["status"] == "suspected" and obj["proposed_by"] == "ai_reading"
    assert sorted(r["id"] for r in obj["evidence"]) == ["N1:m20w", "N2:m31w"]
    before = (_events(db), _plans(db))
    again = await orr.read_after_analysis(db, UID, "N1", now=T0 + timedelta(hours=2),
                                          game=_before("N1", T0), job={"game_id": "N1"})
    assert again["proposed"] == [] and again["evidence_added"] == [] and again["kind_changed"] == []
    assert (_events(db), _plans(db)) == before
    monkeypatch.setenv(orr.AI_READING_FLAG, "false")
    off = _window_db()
    _games(off, GAMES)
    _miss(off, "N1", 20, "piece_safety")
    assert await orr.read_after_analysis(off, UID, "N1", now=T0, game=_before("N1", T0)) is None
    assert off[cr.COLLECTION].docs == []


def test_1_the_worker_calls_the_reading_after_it_writes_the_moves():
    from pathlib import Path

    src = Path(__file__).resolve().parents[1].joinpath("analysis_worker.py").read_text(encoding="utf-8")
    call = "read_after_analysis_sync(user_id, game_id, game=game, job=job, sync_db=db)"
    assert call in src
    assert src.index("complete_analyzed_game_evidence_sync(") < src.index(call)
    # `game` is the game as the job found it: loaded once, at the top.
    job_src = src[src.index("def _process_job("):src.index(call)]
    assert job_src.count("game = db.games.find_one(") == 1


def test_1_compose_switches_the_reading_on_for_the_backend_and_the_workers():
    from pathlib import Path

    import yaml

    compose = yaml.safe_load(Path(__file__).resolve().parents[2].joinpath("docker-compose.yml")
                             .read_text(encoding="utf-8"))
    want = "OBJECTIVES_AI_READING_ENABLED=${OBJECTIVES_AI_READING_ENABLED:-true}"
    for service in ("backend", "analysis-worker"):
        assert want in compose["services"][service]["environment"], service
    # The express worker extends the worker, so it inherits the switch.
    assert compose["services"]["analysis-express"]["extends"]["service"] == "analysis-worker"


@pytest.mark.asyncio
async def test_2_a_miss_on_a_taught_topic_is_knows_it_did_not_use_it():
    db = _DB()
    _set_file(db, _file([]))
    _games(db, GAMES)
    _miss(db, "N1", 20, "piece_safety")
    _miss(db, "N2", 31, "piece_safety")
    await cr.record(db, UID, "piece_safety", "practice_completed", "home_2", now=T0 - timedelta(days=3))
    log = await orr.read_new_games(db, UID, now=T0, game_ids=["N1", "N2"])
    assert log["read_as"] == [{"topic_key": "piece_safety", "kind": "does_not_apply", "why": "taught"}]
    assert (await _obj(db, "piece_safety"))["kind"] == "does_not_apply"


@pytest.mark.asyncio
async def test_2_a_miss_on_a_topic_never_taught_is_not_noticing():
    db = _DB()
    _set_file(db, _file([]))
    _games(db, GAMES)
    _miss(db, "N1", 20, "piece_safety")
    _miss(db, "N2", 31, "piece_safety")
    log = await orr.read_new_games(db, UID, now=T0, game_ids=["N1", "N2"])
    assert log["read_as"] == [{"topic_key": "piece_safety", "kind": "does_not_notice", "why": "never_taught"}]
    assert (await _obj(db, "piece_safety"))["kind"] == "does_not_notice"


@pytest.mark.asyncio
async def test_2_his_explanation_before_reads_the_new_miss():
    # Taught, but he said "I did not see it" on this topic: not noticing.
    db = _DB()
    _set_file(db, _file([]))
    _games(db, GAMES)
    _miss(db, "N1", 20, "piece_safety")
    _miss(db, "N2", 31, "piece_safety")
    await cr.record(db, UID, "piece_safety", "practice_completed", "home_2", now=T0 - timedelta(days=3))
    await cr.record(db, UID, "piece_safety", "responded", "home_2", now=T0 - timedelta(days=2),
                    ref={"kind": "reflection", "id": "r1"}, answer="missed")
    log = await orr.read_new_games(db, UID, now=T0, game_ids=["N1", "N2"])
    assert log["read_as"][0]["why"] == "explained_did_not_see" and log["read_as"][0]["kind"] == "does_not_notice"


@pytest.mark.asyncio
async def test_2_the_clock_explanation_holds_only_where_the_clock_backs_it():
    db = _DB()
    _set_file(db, _file([]))
    _games(db, GAMES)
    _miss(db, "N1", 20, "piece_safety")
    _miss(db, "N2", 31, "piece_safety")
    await cr.record(db, UID, "piece_safety", "responded", "home_2", now=T0 - timedelta(days=2),
                    ref={"kind": "reflection", "id": "r1"}, answer="clock_low")
    await co.write_objective(db, UID, "time_management", strand="retain", status="suspected",
                             kind="does_not_apply", words={"title": "Using your clock"},
                             proposed_by="coach_pass", now=T0 - timedelta(days=2))
    # N1's move was played with 12 seconds left; N2's with 300.
    for row in db.move_observations.docs:
        row["time_left_seconds"] = 12 if row["game_id"] == "N1" else 300
    log = await orr.read_new_games(db, UID, now=T0, game_ids=["N1", "N2"])
    assert log["read_as"][0] == {"topic_key": "piece_safety", "kind": "does_not_apply", "why": "explained_clock"}
    assert [r["id"] for r in (await _obj(db, "time_management"))["evidence"]] == ["N1:m20w"]
    # With time on the clock on every new move, his words do not decide it.
    db2 = _DB()
    _set_file(db2, _file([]))
    _games(db2, GAMES)
    _miss(db2, "N1", 20, "piece_safety")
    _miss(db2, "N2", 31, "piece_safety")
    for row in db2.move_observations.docs:
        row["time_left_seconds"] = 300
    await cr.record(db2, UID, "piece_safety", "responded", "home_2", now=T0 - timedelta(days=2),
                    ref={"kind": "reflection", "id": "r1"}, answer="clock_low")
    log = await orr.read_new_games(db2, UID, now=T0, game_ids=["N1", "N2"])
    assert log["read_as"][0]["why"] == "never_taught"


@pytest.mark.asyncio
async def test_2_a_suspected_objectives_kind_follows_the_reading_but_never_a_does_not_know():
    db = _DB()
    _set_file(db, _file([]))
    _games(db, GAMES)
    _miss(db, "N1", 20, "piece_safety")
    _miss(db, "N1", 25, "opponent_threats")
    for topic, kind in (("piece_safety", "does_not_notice"), ("opponent_threats", "does_not_know")):
        await co.write_objective(db, UID, topic, strand="repair", status="suspected", kind=kind,
                                 words={"title": "T"}, proposed_by="coach_pass", now=T0 - timedelta(days=4))
        await cr.record(db, UID, topic, "practice_completed", "home_2", now=T0 - timedelta(days=3))
    log = await orr.read_new_games(db, UID, now=T0, game_ids=["N1"])
    assert log["kind_changed"] == [{"topic_key": "piece_safety", "from": "does_not_notice", "to": "does_not_apply"}]
    assert (await _obj(db, "opponent_threats"))["kind"] == "does_not_know"
    assert [r["id"] for r in (await _obj(db, "opponent_threats"))["evidence"]] == ["N1:m25w"]


@pytest.mark.asyncio
async def test_3_a_handled_chance_is_progress_on_the_objective():
    db = _DB()
    _set_file(db, _file([]))
    _games(db, GAMES)
    await co.write_objective(db, UID, "opponent_threats", strand="repair", status="seen", kind="does_not_notice",
                             words={"title": "Answering his threats"}, proposed_by="coach_pass",
                             evidence=[{"kind": "game_move", "id": "O3:m14w"}], now=T0 - timedelta(days=4))
    db.move_observations.docs += [_threat_row("N1", 18, True), _threat_row("N2", 9, True),
                                  _threat_row("O2", 22, True),          # O2 is not a new game
                                  # Answered the threat but lost the game doing it (the local
                                  # worker run's Nxf7, 468): not progress. No engine grade: cannot tell.
                                  _threat_row("N1", 5, True, cp=468), _threat_row("N2", 14, True, graded=False)]
    log = await orr.read_new_games(db, UID, now=T0, game_ids=["N1", "N2"])
    assert log["progress_added"] == [{"topic_key": "opponent_threats", "added": 2}]
    obj = await _obj(db, "opponent_threats")
    assert sorted(r["id"] for r in obj["progress"]) == ["N1:m18w", "N2:m9w"]
    assert obj["evidence"] == [{"kind": "game_move", "id": "O3:m14w"}] and obj["status"] == "seen"
    again = await orr.read_new_games(db, UID, now=T0, game_ids=["N1", "N2"])
    assert again["progress_added"] == []
    # A rewrite of the objective's words keeps what the games showed.
    await co.write_objective(db, UID, "opponent_threats", strand="repair", status="seen", kind="does_not_notice",
                             words={"title": "Answering threats"}, proposed_by="coach_pass",
                             evidence=[{"kind": "game_move", "id": "O3:m14w"}], now=T0)
    assert len((await _obj(db, "opponent_threats"))["progress"]) == 2


@pytest.mark.asyncio
async def test_f1_progress_counts_only_games_analysed_after_the_objective():
    """Loop check F1: piece_safety was proposed with 10 evidence moves and at
    once got 80 progress moves from the same games. Only games analysed after
    the objective was made are its progress."""
    db = _DB()
    _set_file(db, _file([]))
    _games(db, GAMES)                         # N1 analysed at T0, N2 a day earlier
    await co.write_objective(db, UID, "opponent_threats", strand="repair", status="seen", kind="does_not_notice",
                             words={"title": "Answering his threats"}, proposed_by="coach_pass",
                             evidence=[{"kind": "game_move", "id": "O3:m14w"}], now=T0 - timedelta(hours=12))
    db.move_observations.docs += [_threat_row("N1", 18, True), _threat_row("N2", 9, True)]
    log = await orr.read_new_games(db, UID, now=T0, game_ids=["N1", "N2"])
    assert log["progress_added"] == [{"topic_key": "opponent_threats", "added": 1}]
    assert [r["id"] for r in (await _obj(db, "opponent_threats"))["progress"]] == ["N1:m18w"]


@pytest.mark.asyncio
async def test_f1_an_objective_proposed_now_gets_no_progress_from_the_games_that_proposed_it():
    db = _DB()
    _set_file(db, _file([]))
    _games(db, GAMES)
    for gid in ("N1", "N2"):
        _miss(db, gid, 30, "piece_safety")
    base = {"user_id": UID, "color": "white", "execution_quality": "good", "cp_loss": 0}
    db.move_observations.docs += [
        {**base, "game_id": gid, "move_number": 12, "ply": 24,
         "destination_safety_exact": {"eligible": True, "outcome": "handled"}} for gid in ("N1", "N2")]
    log = await orr.read_new_games(db, UID, now=T0 + timedelta(minutes=1), game_ids=["N1", "N2"])
    assert log["proposed"] == ["piece_safety"] and log["progress_added"] == []
    assert (await _obj(db, "piece_safety"))["progress"] in (None, [])


@pytest.mark.asyncio
async def test_4_new_games_never_change_the_lead_or_the_plan_step():
    """A seen lead (with its lesson), new games that repeat it, show a new
    topic twice, and handle its chances: the lead, its kind and its activity
    are the same before and after; the new topic is only suspected."""
    from services import daily_plan as dp

    db = _DB()
    _set_file(db, _file([]))
    _games(db, GAMES)
    idea = next(i for i in ("theme:fork", "theme:defensive_move", "theme:mate_in_one") if dp.idea_has_task(i))
    await co.write_objective(db, UID, "opponent_threats", strand="repair", status="seen", kind="does_not_notice",
                             words={"title": "Answering his threats"}, proposed_by="coach_pass", lead=True,
                             teach={"idea": idea}, evidence=[{"kind": "game_move", "id": "O3:m14w"}],
                             now=T0 - timedelta(days=4))
    topics = await cr.read_topics(db, UID)
    lead_before, change_before = co.choose_lead(None, topics, T0)
    assert lead_before and lead_before["topic_key"] == "opponent_threats"
    db.move_observations.docs += [_threat_row("N1", 18, True), _threat_row("N2", 9, False)]
    _miss(db, "N1", 25, "opponent_threats")
    _miss(db, "N1", 30, "piece_safety")
    _miss(db, "N2", 12, "piece_safety")
    await cr.record(db, UID, "opponent_threats", "practice_completed", "home_2", now=T0 - timedelta(days=3))
    log = await orr.read_new_games(db, UID, now=T0, game_ids=["N1", "N2"])
    assert "opponent_threats" in log["left_alone"] and log["kind_changed"] == []
    assert log["proposed"] == ["piece_safety"] and (await _obj(db, "piece_safety"))["status"] == "suspected"
    lead_after, change_after = co.choose_lead(None, await cr.read_topics(db, UID), T0)
    keep = ("topic_key", "kind", "status", "strand", "activity")
    assert {k: lead_after.get(k) for k in keep} == {k: lead_before.get(k) for k in keep}
    assert change_after == change_before
    assert (await _obj(db, "opponent_threats"))["kind"] == "does_not_notice"


@pytest.mark.asyncio
async def test_3_on_a_tactics_topic_progress_needs_the_chance_taken():
    """The local worker run, 17 Dec: Rf1 skipped a proved free piece at a cost
    of 46. The watch calls that handled (it did as well as the chance); as
    progress on a tactics objective it is not."""
    db = _DB()
    _set_file(db, _file([]))
    _games(db, GAMES)
    await co.write_objective(db, UID, "missed_tactic", strand="repair", status="suspected", kind="does_not_notice",
                             words={"title": "Spotting what you can win"}, proposed_by="coach_pass",
                             now=T0 - timedelta(days=4))
    base = {"user_id": UID, "color": "white", "execution_quality": "good"}
    db.move_observations.docs += [
        {**base, "game_id": "N1", "move_number": 6, "ply": 12, "cp_loss": 46,
         "tactic_opportunity": {"free_material": {"eligible": True, "fires": True}}},       # skipped, cheap
        {**base, "game_id": "N2", "move_number": 11, "ply": 22, "cp_loss": 0,
         "tactic_opportunity": {"fork": {"eligible": True, "fires": False}}},              # took the fork
    ]
    log = await orr.read_new_games(db, UID, now=T0, game_ids=["N1", "N2"])
    assert log["progress_added"] == [{"topic_key": "missed_tactic", "added": 1}]
    assert [r["id"] for r in (await _obj(db, "missed_tactic"))["progress"]] == ["N2:m11w"]


# ------------------------------------- only new games: played recently, read once
# Coordinator, 17 Dec: a rebuild that re-analyses old games, a first import of
# 60 old ones, or a re-queue must not read as new games for every student.
@pytest.mark.asyncio
async def test_guard_an_old_game_analysed_today_reads_nothing(monkeypatch):
    monkeypatch.setenv(orr.AI_READING_FLAG, "true")
    db = _window_db()
    _set_file(db, _file([]))
    _games(db, GAMES)
    for g in db.games.docs:
        g["played_at_utc"] -= timedelta(days=400)          # a first import of old games
    _miss(db, "N1", 20, "piece_safety")
    _miss(db, "N2", 31, "piece_safety")
    out = await orr.read_after_analysis(db, UID, "N1", now=T0, game=_before("N1", T0 - timedelta(days=400)))
    assert out == {"skipped": ["old_game"]} and db[cr.COLLECTION].docs == []
    # Asked directly (next_conversation's backstop) with old games: nothing either.
    log = await orr.read_new_games(db, UID, now=T0, game_ids=["N1", "N2"])
    assert log["proposed"] == [] and log["read_as"] == [] and db[cr.COLLECTION].docs == []


@pytest.mark.asyncio
async def test_guard_a_reanalysed_recent_game_reads_nothing(monkeypatch):
    monkeypatch.setenv(orr.AI_READING_FLAG, "true")
    db = _window_db()
    _set_file(db, _file([]))
    _games(db, GAMES)
    _miss(db, "N1", 20, "piece_safety")
    _miss(db, "N2", 31, "piece_safety")
    # It was analysed before this job (analyzed_at stays on the game when it
    # is re-queued: routes/games.py sets is_analyzed False only) ...
    out = await orr.read_after_analysis(db, UID, "N1", now=T0,
                                        game=_before("N1", T0, analyzed_at=T0 - timedelta(days=1)))
    assert out == {"skipped": ["reanalysis"]}
    # ... or the job says so (scripts/reanalyze_all_games.py).
    out = await orr.read_after_analysis(db, UID, "N1", now=T0, game=_before("N1", T0),
                                        job={"game_id": "N1", "reanalysis": True})
    assert out == {"skipped": ["reanalysis"]}
    assert db[cr.COLLECTION].docs == []


@pytest.mark.asyncio
async def test_guard_a_fresh_recent_game_reads(monkeypatch):
    monkeypatch.setenv(orr.AI_READING_FLAG, "true")
    db = _window_db()
    _set_file(db, _file([]))
    _games(db, GAMES)
    _miss(db, "N1", 20, "piece_safety")
    _miss(db, "N2", 31, "piece_safety")
    out = await orr.read_after_analysis(db, UID, "N1", now=T0, game=_before("N1", T0), job={"game_id": "N1"})
    assert out["proposed"] == ["piece_safety"]


def test_guard_skip_reasons():
    now = T0
    assert orr.skip_reason(None, None, now) == "no_game"
    assert orr.skip_reason({"game_id": "g"}, None, now) == "no_date"
    assert orr.skip_reason({"date_played": (now - timedelta(days=2)).isoformat()}, {}, now) is None
    assert orr.skip_reason({"date_played": (now - timedelta(days=9)).isoformat()}, {}, now) == "old_game"
    assert orr.skip_reason({"played_at_utc": now - timedelta(days=7, minutes=1)}, {}, now) == "old_game"
    assert orr.skip_reason({"played_at_utc": now + timedelta(hours=2)}, {}, now) == "old_game"


@pytest.mark.asyncio
async def test_guard_the_window_picks_by_played_date_not_analysed_date():
    db = _window_db()
    _games(db, ["P1", "P2", "P3"])
    games = {g["game_id"]: g for g in db.games.docs}
    games["P1"].update(played_at_utc=T0 - timedelta(days=1), analyzed_at=T0 - timedelta(days=30))
    games["P2"].update(played_at_utc=T0 - timedelta(days=300), analyzed_at=T0)       # re-analysed old game
    games["P3"].pop("played_at_utc")
    games["P3"].update(played_at_utc=None, date_played=(T0 - timedelta(days=2)).isoformat())
    assert await orr.recent_game_ids(db, UID, T0) == ["P1", "P3"]


# ----------------------------------------------------- the first reading
# Mohit, 17 Dec: "Existing students: Historical games should still inform the
# initial student profile. The seven-day rule should apply only to ongoing
# coaching updates."
def _old_history(db, n=40, loose=12, days_ago=200):
    """n old games, one piece-safety chance each: `loose` missed, the rest
    handled (12 of 40 = 30%, over Mohit's 25% bar), two missed checks (the
    coach file's habit), and pawn-structure misses (no calibrated rate)."""
    ids = [f"H{i:02d}" for i in range(n)]
    for i, gid in enumerate(ids):
        db.games.docs.append({"user_id": UID, "game_id": gid, "is_analyzed": True, "platform": "lichess",
                              "rated": True, "user_color": "white",
                              "played_at_utc": T0 - timedelta(days=days_ago + i),
                              "analyzed_at": T0 - timedelta(days=days_ago + i)})
        missed = i < loose
        db.move_observations.docs.append({
            "user_id": UID, "game_id": gid, "move_number": 14, "color": "white", "ply": 28,
            "destination_safety_exact": {"eligible": True, "outcome": "miss" if missed else "handled"},
            "missed_pattern": "piece_safety" if missed else None, "cp_loss": 320 if missed else 0,
            "execution_quality": "blunder" if missed else "good"})
    for gid in ids[:2]:
        _miss(db, gid, 22, "missed_tactic")
    for gid in ids[2:5]:
        _miss(db, gid, 30, "pawn_structure", cp=150)
        _miss(db, gid, 34, "king_safety", cp=200)
    return ids


def _student(db):
    db.users.docs.append({"user_id": UID, "email": "s@test.invalid"})


def _marker(db):
    return next(u for u in db.users.docs if u["user_id"] == UID).get(orr.FIRST_READING_FIELD)


@pytest.mark.asyncio
async def test_first_reading_turns_history_into_suspected_objectives_once(monkeypatch):
    monkeypatch.setenv(orr.AI_READING_FLAG, "true")
    db = _window_db()
    _set_file(db, _file([]))
    _student(db)
    _old_history(db)
    log = await orr.first_reading(db, UID, now=T0)
    # missed_tactic is the lead (the coach file's habit): never a second objective (F3).
    assert log["proposed"] == ["piece_safety"]
    assert [e["topic_key"] for e in log["on_lead"]] == ["missed_tactic"]
    assert log["progress_added"] == []           # history is not improvement (F1)
    # pawn_structure has no title of its own (F2) -- nor a calibrated rate.
    assert {"topic_key": "pawn_structure", "why": "no title of its own"} in log["refused"]
    # king_safety has a title but no calibrated rate: three misses in forty
    # games are not a weakness.
    assert {"topic_key": "king_safety", "games": 3, "bar": "rate"} in log["not_enough"]
    obj = await _obj(db, "piece_safety")
    assert obj["status"] == "suspected" and obj["proposed_by"] == "ai_reading" and obj["reading"] == "first"
    assert obj["title"] == "Keeping your pieces safe" and len(obj["evidence"]) == 12
    assert await _obj(db, "missed_tactic") is None
    mark = _marker(db)
    assert mark["at"] == T0 and mark["games"] == 40 and mark["proposed"] == ["piece_safety"]
    # A second call writes nothing.
    before = (_events(db), _plans(db), repr(mark))
    assert await orr.first_reading(db, UID, now=T0 + timedelta(days=1)) is None
    assert (_events(db), _plans(db), repr(_marker(db))) == before


@pytest.mark.asyncio
async def test_first_reading_never_runs_twice_even_after_every_objective_is_dropped(monkeypatch):
    monkeypatch.setenv(orr.AI_READING_FLAG, "true")
    db = _window_db()
    _set_file(db, _file([]))
    _student(db)
    _old_history(db)
    await orr.first_reading(db, UID, now=T0)
    for topic in ("piece_safety",):
        await cr.record(db, UID, topic, "objective_dropped", "objectives", now=T0 + timedelta(days=2),
                        strand="repair", kind="does_not_notice")
        assert (await _obj(db, topic))["status"] == "dropped"
    before = (_events(db), _plans(db))
    assert await orr.first_reading(db, UID, now=T0 + timedelta(days=3)) is None
    assert (_events(db), _plans(db)) == before


@pytest.mark.asyncio
@pytest.mark.parametrize("dropped", [False, True])
async def test_a_student_with_objectives_gets_no_first_reading(monkeypatch, dropped):
    monkeypatch.setenv(orr.AI_READING_FLAG, "true")
    db = _window_db()
    _set_file(db, _file([]))
    _student(db)
    _old_history(db)
    await co.write_objective(db, UID, "opponent_threats", strand="repair", status="suspected",
                             kind="does_not_notice", words={"title": "Answering his threats"},
                             proposed_by="coach_pass", now=T0 - timedelta(days=9))
    if dropped:
        await cr.record(db, UID, "opponent_threats", "objective_dropped", "objectives",
                        now=T0 - timedelta(days=8), strand="repair", kind="does_not_notice")
        assert (await _obj(db, "opponent_threats"))["status"] == "dropped"
    out = await orr.first_reading(db, UID, now=T0)
    assert out == {"skipped": ["had_objectives"]} and _marker(db)["skipped"] == "had_objectives"
    assert await _obj(db, "piece_safety") is None and await _obj(db, "missed_tactic") is None


@pytest.mark.asyncio
async def test_first_reading_skips_variants_duplicates_and_coach_games(monkeypatch):
    monkeypatch.setenv(orr.AI_READING_FLAG, "true")
    db = _window_db()
    _set_file(db, _file([]))
    _student(db)
    ids = _old_history(db)
    site = '[Site "https://lichess.org/{}"]\n'
    for g in db.games.docs:
        g["pgn"] = site.format(g["game_id"]) + "1. e4 e5 *"
    db.games.docs[0]["pgn"] = '[Variant "Crazyhouse"]\n' + db.games.docs[0]["pgn"]
    db.games.docs[1]["platform"] = "coach"
    db.games.docs.append({**db.games.docs[2], "game_id": "DUP"})
    games, rows = await orr._history(db, UID)
    got = [g["game_id"] for g in games]
    assert ids[0] not in got and ids[1] not in got and "DUP" not in got and len(got) == 38


@pytest.mark.asyncio
async def test_first_reading_waits_until_his_games_are_all_analysed(monkeypatch):
    """A first import comes through the worker one game at a time: the reading
    waits for the last one, or the first old game would be read alone."""
    monkeypatch.setenv(orr.AI_READING_FLAG, "true")
    db = _window_db()
    _set_file(db, _file([]))
    _student(db)
    _old_history(db)
    db.analysis_queue.docs += [{"user_id": UID, "game_id": "H39", "status": "processing"},
                               {"user_id": UID, "game_id": "H40", "status": "pending"}]
    assert await orr.first_reading(db, UID, now=T0, finishing_game="H39") == {"waiting": ["analysis_queue"]}
    assert _marker(db) is None and db[cr.COLLECTION].docs == []
    db.analysis_queue.docs[1]["status"] = "completed"
    # The worker finishing the last one: its own job is still "processing".
    log = await orr.first_reading(db, UID, now=T0, finishing_game="H39")
    assert log["proposed"] and _marker(db)


@pytest.mark.asyncio
async def test_old_games_still_skip_the_seven_day_reader_after_the_first_reading(monkeypatch):
    monkeypatch.setenv(orr.AI_READING_FLAG, "true")
    db = _window_db()
    _set_file(db, _file([]))
    _student(db)
    ids = _old_history(db)
    await orr.first_reading(db, UID, now=T0)
    before = (_events(db), _plans(db))
    log = await orr.read_new_games(db, UID, now=T0, game_ids=ids)
    assert log["read_as"] == [] and log["proposed"] == [] and log["evidence_added"] == []
    out = await orr.read_after_analysis(db, UID, ids[0], now=T0,
                                        game=_before(ids[0], T0 - timedelta(days=200)), job={"game_id": ids[0]})
    assert out == {"skipped": ["old_game"]}
    assert (_events(db), _plans(db)) == before


@pytest.mark.asyncio
async def test_the_worker_gives_a_never_read_student_his_first_reading_on_a_skipped_game(monkeypatch):
    monkeypatch.setenv(orr.AI_READING_FLAG, "true")
    db = _window_db()
    _set_file(db, _file([]))
    _student(db)
    ids = _old_history(db)
    out = await orr.read_after_analysis(db, UID, ids[0], now=T0,
                                        game=_before(ids[0], T0 - timedelta(days=200)), job={"game_id": ids[0]})
    assert out["skipped"] == ["old_game"] and out["first_reading"][0]["proposed"] == ["piece_safety"]


def test_a_skipped_game_of_a_read_student_opens_no_client(monkeypatch):
    """A rebuild re-analyses every old game: once his first reading is done,
    each skipped game costs one read on the worker's own connection."""
    monkeypatch.setenv(orr.AI_READING_FLAG, "true")

    class _Users:
        def find_one(self, query, projection=None):
            return {orr.FIRST_READING_FIELD: {"at": T0}}

    class _SyncDB:
        users = _Users()

    import motor.motor_asyncio as mm

    def no_client(*a, **k):
        raise AssertionError("a client was opened")
    monkeypatch.setattr(mm, "AsyncIOMotorClient", no_client)
    out = orr.read_after_analysis_sync(UID, "H01", game=_before("H01", T0, analyzed_at=T0), job={},
                                       sync_db=_SyncDB())
    assert out == {"skipped": ["reanalysis"]}


@pytest.mark.asyncio
async def test_switched_off_there_is_no_first_reading(monkeypatch):
    monkeypatch.setenv(orr.AI_READING_FLAG, "false")
    db = _window_db()
    _set_file(db, _file([]))
    _student(db)
    _old_history(db)
    assert await orr.first_reading(db, UID, now=T0) is None
    assert _marker(db) is None and db[cr.COLLECTION].docs == []


def _projecting(coll):
    """Make a fake's find_one answer as Mongo does: only the projected keys
    the document has ({} when it has none of them)."""
    plain = coll.find_one

    async def find_one(query, projection=None, *a, **k):
        doc = await plain(query, *a, **k)
        if doc is None or not projection:
            return doc
        keep = [f for f, on in projection.items() if on and f != "_id"]
        return {f: doc[f] for f in keep if f in doc}
    coll.find_one = find_one
    return coll


@pytest.mark.asyncio
async def test_a_student_with_no_marker_is_not_read_as_no_student(monkeypatch):
    """Found on the local worker run: {"_id": 0, marker: 1} gives {} for a
    student with no marker, and {} was taken for no student."""
    monkeypatch.setenv(orr.AI_READING_FLAG, "true")
    db = _window_db()
    _set_file(db, _file([]))
    _student(db)
    _old_history(db)
    _projecting(db.users)
    log = await orr.first_reading(db, UID, now=T0)
    assert log and log["proposed"] and _marker(db)


def test_the_worker_check_reads_a_student_with_no_marker(monkeypatch):
    monkeypatch.setenv(orr.AI_READING_FLAG, "true")
    seen = []

    class _Users:
        def find_one(self, query, projection=None):
            doc = {"user_id": UID, "email": "s@test.invalid"}
            return {f: doc[f] for f, on in projection.items() if on and f in doc}

    class _SyncDB:
        users = _Users()

    async def fake_read(db, uid, gid, **kw):
        seen.append(uid)
        return {"skipped": ["old_game"]}
    monkeypatch.setattr(orr, "read_after_analysis", fake_read)
    out = orr.read_after_analysis_sync(UID, "H01", game=_before("H01", T0 - timedelta(days=300)), job={},
                                       sync_db=_SyncDB())
    assert seen == [UID] and out == {"skipped": ["old_game"]}


def test_the_first_readings_rate_uses_his_band_like_the_day_card(monkeypatch):
    """The drill rule's peer rate is his band's (rating_band_of, as
    daily_plan.habit_evidence reads it), not the pooled one."""
    from services import curriculum_map as cm
    from services.player_coach_plan import rating_band_of
    seen = []

    def say(habit, counts, games_read, band):
        seen.append(band)
        return cm.HABIT_NEEDS
    monkeypatch.setattr(cm, "_games_say", say)
    games = [{"game_id": f"G{i}", "user_rating": 1500, "user_color": "white", "platform": "lichess", "rated": True}
             for i in range(5)]
    assert orr._needs_by_rate("piece_safety", games, []) is True
    assert seen == [rating_band_of(games)] and seen[0] is not None


# ------------------- two first games in one sync (CURRICULUM session, 17 Dec)
def _two_new_games(db):
    """Two fresh games, both analysed, both with a loose piece."""
    for gid, hours in (("NA", 3), ("NB", 2)):
        db.games.docs.append({"user_id": UID, "game_id": gid, "is_analyzed": True, "platform": "lichess",
                              "rated": True, "user_color": "white",
                              "played_at_utc": T0 - timedelta(hours=hours), "analyzed_at": T0})
        _miss(db, gid, 12, "piece_safety")


@pytest.mark.asyncio
async def test_two_first_games_in_one_sync_still_get_the_first_reading(monkeypatch):
    """S11 copy, two games queued together: the first one to finish proposed
    piece_safety from new games, and the first reading, when the second
    landed, saw "had objectives" and never read his history. Now the
    new-games reading waits with it, and the first reading reads all."""
    monkeypatch.setenv(orr.AI_READING_FLAG, "true")
    db = _window_db()
    _set_file(db, _file([]))
    _student(db)
    _old_history(db)
    _two_new_games(db)
    db.analysis_queue.docs += [{"user_id": UID, "game_id": "NA", "status": "processing"},
                               {"user_id": UID, "game_id": "NB", "status": "pending"}]
    out = await orr.read_after_analysis(db, UID, "NA", now=T0, game=_before("NA", T0 - timedelta(hours=3)),
                                        job={"game_id": "NA"})
    assert out["skipped"] == ["first_reading_waiting"] and out["first_reading"] == [{"waiting": ["analysis_queue"]}]
    assert db[cr.COLLECTION].docs == [] and _marker(db) is None
    db.analysis_queue.docs[0]["status"] = "completed"
    db.analysis_queue.docs[1]["status"] = "processing"
    out = await orr.read_after_analysis(db, UID, "NB", now=T0, game=_before("NB", T0 - timedelta(hours=2)),
                                        job={"game_id": "NB"})
    first = out["first_reading"][0]
    assert first["proposed"] == ["piece_safety"] and "skipped" not in _marker(db)
    obj = await _obj(db, "piece_safety")
    assert obj["reading"] == "first" and {"NA:m12w", "NB:m12w"} <= {r["id"] for r in obj["evidence"]}


@pytest.mark.asyncio
async def test_a_student_with_objectives_is_marked_at_once_even_while_games_wait(monkeypatch):
    monkeypatch.setenv(orr.AI_READING_FLAG, "true")
    db = _window_db()
    _set_file(db, _file([]))
    _student(db)
    _two_new_games(db)
    await co.write_objective(db, UID, "piece_safety", strand="repair", status="suspected",
                             kind="does_not_notice", words={"title": "Keeping your pieces safe"},
                             proposed_by="coach_pass", now=T0 - timedelta(days=9))
    db.analysis_queue.docs += [{"user_id": UID, "game_id": "NA", "status": "processing"},
                               {"user_id": UID, "game_id": "NB", "status": "pending"}]
    out = await orr.read_after_analysis(db, UID, "NA", now=T0, game=_before("NA", T0 - timedelta(hours=3)),
                                        job={"game_id": "NA"})
    assert _marker(db)["skipped"] == "had_objectives" and "skipped" not in out
    assert {"topic_key": "piece_safety", "added": 2} in out["evidence_added"]


@pytest.mark.asyncio
async def test_a_visit_while_the_first_reading_waits_reads_no_new_games(monkeypatch):
    monkeypatch.setenv(orr.AI_READING_FLAG, "true")
    db = _window_db()
    _set_file(db, _file([]))
    _student(db)
    _two_new_games(db)
    db.analysis_queue.docs.append({"user_id": UID, "game_id": "NC", "status": "pending"})
    called = []

    async def spy(*a, **k):
        called.append(k.get("game_ids"))
        return {}
    monkeypatch.setattr(orr, "read_new_games", spy)
    assert await orr.read_for_visit(db, UID, T0, ["NA", "NB"]) == {"waiting": ["analysis_queue"]}
    assert called == []
    db.analysis_queue.docs[0]["status"] = "completed"
    await orr.read_for_visit(db, UID, T0, ["NA", "NB"])
    assert called == [["NA", "NB"]] and _marker(db)


@pytest.mark.asyncio
async def test_a_fresh_students_first_job_runs_the_first_reading_before_the_new_game_reading(monkeypatch):
    """Loop check F12: a student with no marker, whose first job is a new
    game: the first reading runs first (and marks), then the new-game
    reading runs on top, in the worker as on his visit."""
    monkeypatch.setenv(orr.AI_READING_FLAG, "true")
    db = _window_db()
    _set_file(db, _file([]))
    _student(db)
    db.games.docs.append({"user_id": UID, "game_id": "F1", "is_analyzed": True, "platform": "lichess",
                          "rated": True, "user_color": "white", "played_at_utc": T0 - timedelta(hours=1),
                          "analyzed_at": T0})
    _miss(db, "F1", 12, "piece_safety")
    db.analysis_queue.docs.append({"user_id": UID, "game_id": "F1", "status": "processing"})
    order = []
    real_first, real_new = orr.first_reading, orr.read_new_games

    async def first(*a, **k):
        order.append("first")
        return await real_first(*a, **k)

    async def new(*a, **k):
        order.append("new")
        return await real_new(*a, **k)
    monkeypatch.setattr(orr, "first_reading", first)
    monkeypatch.setattr(orr, "read_new_games", new)
    out = await orr.read_after_analysis(db, UID, "F1", now=T0, game=_before("F1", T0 - timedelta(hours=1)),
                                        job={"game_id": "F1"})
    assert order == ["first", "new"] and _marker(db) and "skipped" not in out
    # One game is not his history: the first reading read it and proposed nothing.
    assert "first_reading" in out and not out["first_reading"][0].get("proposed")
    order.clear()
    await orr.read_for_visit(db, UID, T0, ["F1"])
    assert order == ["first", "new"]


# -------------------- new games compared with his history (coordinator, 17 Dec)
def _loose_history(db, n, missed, days_ago=30):
    """n older analysed games, one piece-safety chance each, `missed` of them missed."""
    for i in range(n):
        gid = f"P{i:02d}"
        db.games.docs.append({"user_id": UID, "game_id": gid, "is_analyzed": True, "platform": "lichess",
                              "rated": True, "user_color": "white",
                              "played_at_utc": T0 - timedelta(days=days_ago + i),
                              "analyzed_at": T0 - timedelta(days=days_ago + i)})
        db.move_observations.docs.append({
            "user_id": UID, "game_id": gid, "move_number": 14, "color": "white", "ply": 28,
            "destination_safety_exact": {"eligible": True, "outcome": "miss" if i < missed else "handled"},
            "missed_pattern": "piece_safety" if i < missed else None, "cp_loss": 320 if i < missed else 0,
            "execution_quality": "blunder" if i < missed else "good"})


def _two_new_loose(db):
    for gid, hours in (("NA", 3), ("NB", 2)):
        db.games.docs.append({"user_id": UID, "game_id": gid, "is_analyzed": True, "platform": "lichess",
                              "rated": True, "user_color": "white",
                              "played_at_utc": T0 - timedelta(hours=hours), "analyzed_at": T0})
        db.move_observations.docs.append({
            "user_id": UID, "game_id": gid, "move_number": 12, "color": "white", "ply": 24,
            "destination_safety_exact": {"eligible": True, "outcome": "miss"},
            "missed_pattern": "piece_safety", "cp_loss": 300, "execution_quality": "blunder"})


def test_the_rate_words_match_the_curriculums():
    from services import curriculum_map as cm
    assert (orr._HABIT_NEEDS, orr._HABIT_KEEPS) == (cm.HABIT_NEEDS, cm.HABIT_KEEPS)


@pytest.mark.asyncio
async def test_s11_two_new_misses_against_a_fine_history_are_not_a_new_concern():
    """S11: 3% over 209 chances, then two new games with a loose piece. With
    the new games in, his rate is still fine: nothing is proposed."""
    db = _window_db()
    _set_file(db, _file([]))
    _loose_history(db, 20, missed=1)
    _two_new_loose(db)                                   # 3 of 22: still "keeps"
    log = await orr.read_new_games(db, UID, now=T0, game_ids=["NA", "NB"])
    assert log["proposed"] == [] and log["history_keeps"] == [{"topic_key": "piece_safety", "moves": 2}]
    assert await _obj(db, "piece_safety") is None


@pytest.mark.asyncio
async def test_a_real_change_in_the_new_games_is_proposed():
    """His history alone keeps it (4 of 20); with the two new misses he is
    over the bar (6 of 22): proposed, with the new moves as evidence."""
    db = _window_db()
    _set_file(db, _file([]))
    _loose_history(db, 20, missed=4)
    games, rows = await orr._history(db, UID)
    assert orr._rate_verdict("piece_safety", [g for g in games if g["game_id"] not in ("NA", "NB")], rows) == "keeps"
    _two_new_loose(db)
    log = await orr.read_new_games(db, UID, now=T0, game_ids=["NA", "NB"])
    assert log["proposed"] == ["piece_safety"] and log["history_keeps"] == []
    assert [r["id"] for r in (await _obj(db, "piece_safety"))["evidence"]] == ["NB:m12w", "NA:m12w"]


@pytest.mark.asyncio
async def test_a_fine_history_adds_no_evidence_to_a_suspected_objective():
    db = _window_db()
    _set_file(db, _file([]))
    _loose_history(db, 20, missed=1)
    await co.write_objective(db, UID, "piece_safety", strand="repair", status="suspected", kind="does_not_notice",
                             words={"title": "Keeping your pieces safe"}, proposed_by="coach_pass",
                             now=T0 - timedelta(days=9))
    _two_new_loose(db)
    log = await orr.read_new_games(db, UID, now=T0, game_ids=["NA", "NB"])
    assert log["evidence_added"] == [] and log["history_keeps"][0]["topic_key"] == "piece_safety"
    assert (await _obj(db, "piece_safety"))["evidence"] == []
