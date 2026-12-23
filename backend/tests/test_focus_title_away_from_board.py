"""A title is read where no board is (coordinator, 23 Dec, R170 live check).

Home showed the reading's objective as "Before launching an attack, ... In this
position, the king is vulnerable and a clear defensive move is…" on the focus
card, the day card's step (title and reason) and "Before your next game". The
title is now the first whole sentence that does not need the board, when the
words are READ (the stored row shows right with no write) and when they are
written."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services import coach_reading as cr_read  # noqa: E402
from services import coaching_objective as co  # noqa: E402
from services import coaching_relationship as cr  # noqa: E402
from services import daily_plan as dp  # noqa: E402
from services import home_dashboard as hd  # noqa: E402
from tests.test_coaching_relationship_read import T0, UID  # noqa: E402
from tests.test_home_dashboard_reading import STORED, TODAY  # noqa: E402
from tests.test_objectives_picker import _DB  # noqa: E402

# The title stored on prod for the R170 reading, as the live page showed it.
OLD = ("Before launching an attack, look for the opponent\u2019s forcing checks and captures. "
       "In this position, the king is vulnerable and a clear defensive move is\u2026")
SHORT = "Before launching an attack, look for the opponent\u2019s forcing checks and captures"
BOARD_WORDS = ("In this position", "\u2026", "vulnerable")


# ------------------------------------------------------------- the helper
@pytest.mark.parametrize("title,want", [
    (OLD, SHORT),
    # One sentence: nothing to choose from, left as it is.
    ("Keeping your pieces safe", "Keeping your pieces safe"),
    ("Look here before you attack", "Look here before you attack"),
    ("Spotting what you can win.", "Spotting what you can win."),
    # The first sentence needs the board: the next whole one is the title.
    ("Check e4 first. Count the attackers before you take.", "Count the attackers before you take"),
    ("Name their threat. Then play Nf3.", "Name their threat"),
    ("Here the bishop is loose. Ask what is undefended.", "Ask what is undefended"),
    # Every sentence needs the board: the title as it is.
    ("Look here. Play e4.", "Look here. Play e4."),
    (None, None), ("", None),
])
def test_the_title_is_a_whole_sentence_that_needs_no_board(title, want):
    assert co.away_from_board(title)[0] == want


def test_the_other_whole_sentences_go_before_what_to_do():
    title, todo = co.away_from_board("Name the threat. Then count the defenders. In this position f7 is weak.",
                                     "Ask what their move changed.")
    assert title == "Name the threat"
    assert todo == "Then count the defenders. Ask what their move changed."


def test_what_to_do_of_several_sentences_drops_the_board_ones():
    assert co.away_from_board("T", "Ask what changed. Here the knight is loose. Then choose.")[1] \
        == "Ask what changed. Then choose."
    # One sentence is left as it is, like a title.
    assert co.away_from_board("T", "Play Nxe5 next time.")[1] == "Play Nxe5 next time."
    assert co.away_from_board("T", None)[1] is None


# ------------------------------------------------- the stored row, no write
async def _stored_old_row():
    """The reading's objective as it sits on prod: the old cut title."""
    db = _DB()
    topic = await cr_read.lead_from_reading(db, UID, STORED, now=T0)
    await db[cr.COLLECTION].update_one(
        {"user_id": UID, "topic_key": topic},
        {"$set": {"objective_words": {"title": OLD, "what_to_do": "What did their last move change?"}}})
    return db, topic


@pytest.mark.asyncio
async def test_the_stored_cut_title_reads_short_and_the_row_is_not_changed():
    db, topic = await _stored_old_row()
    doc = next(d for d in await cr.read_topics(db, UID) if d["topic_key"] == topic)
    assert doc["objective_words"]["title"] == OLD
    obj = co.objective_of(doc)
    assert obj["title"] == SHORT
    assert obj["what_to_do"] == "What did their last move change?"
    again = next(d for d in await cr.read_topics(db, UID) if d["topic_key"] == topic)
    assert again["objective_words"]["title"] == OLD


@pytest.mark.asyncio
async def test_the_focus_card_the_next_game_card_and_the_day_step_say_the_short_title():
    db, topic = await _stored_old_row()
    lead, _ = co.choose_lead(TODAY, await cr.read_topics(db, UID), T0)
    assert lead["topic_key"] == topic and lead["title"] == SHORT

    # The focus card; "Before your next game" says coach.focus.title.
    coach = hd.coach_reading(lead)
    assert coach["focus"]["title"] == SHORT
    # The day card's step: its title and its reason.
    task = dp.objective_task(lead, 1200, (), T0.date())
    assert task["title"] == SHORT
    assert task["text"] == ("Position 1 of 1. This is part of what we are working on: "
                            "before launching an attack, look for the opponent\u2019s forcing checks and captures.")
    for shown in (coach["focus"]["title"], coach["headline"], task["title"], task["text"]):
        assert not any(w in shown for w in BOARD_WORDS), shown


@pytest.mark.asyncio
@pytest.mark.parametrize("proposer,topic", [
    ("code", "piece_safety"), ("coach_pass", "piece_safety"),
    # objective_reading's PROPOSER is "ai_reading" too, on catalogue topics.
    ("ai_reading", "piece_safety"),
    # A coach's own need: topic.
    ("coach_pass", "need:check_their_threat")])
async def test_words_the_letter_did_not_write_are_read_as_they_were_written(proposer, topic):
    """objective_of runs for every student; only the letter's words are
    shortened (coordinator, 23 Dec)."""
    words = {"title": "Spotting what you can win. Here the knight is loose.",
             "what_to_do": "Before you move, check what defends f7. Then look again right now."}
    db = _DB()
    await co.write_objective(db, UID, topic, strand="repair", status="suspected",
                             kind="does_not_know", words=words, proposed_by=proposer, now=T0)
    doc = next(d for d in await cr.read_topics(db, UID) if d["topic_key"] == topic)
    assert not co.from_a_letter(doc["topic_key"], doc["objective_plan"])
    obj = co.objective_of(doc)
    assert (obj["title"], obj["what_to_do"]) == (words["title"], words["what_to_do"])


@pytest.mark.asyncio
async def test_the_same_words_from_a_reading_are_shortened():
    db, topic = await _stored_old_row()
    doc = next(d for d in await cr.read_topics(db, UID) if d["topic_key"] == topic)
    assert doc["objective_plan"]["proposed_by"] == "ai_reading"
    assert co.objective_of(doc)["title"] == SHORT


# -------------------------------------------- today's card, built before
@pytest.mark.asyncio
async def test_an_untouched_step_built_with_the_old_words_takes_the_new_ones():
    db, _ = await _stored_old_row()
    lead, _ = co.choose_lead(TODAY, await cr.read_topics(db, UID), T0)
    fresh = {**dp.objective_task(lead, 1200, (), T0.date()), "slot": "fix"}
    stored = [{**fresh, "title": OLD, "text": f"Position 1 of 1. This is part of what we are working on: {OLD}"}]
    row = next(t for t in dp.merge_tasks(stored, [fresh], set(), "long") if t["slot"] == "fix")
    assert row["title"] == SHORT and "In this position" not in row["text"]


@pytest.mark.asyncio
async def test_a_step_he_has_touched_keeps_its_words():
    db, _ = await _stored_old_row()
    lead, _ = co.choose_lead(TODAY, await cr.read_topics(db, UID), T0)
    fresh = {**dp.objective_task(lead, 1200, (), T0.date()), "slot": "fix"}
    stored = [{**fresh, "title": OLD, "done_at": T0}]
    row = next(t for t in dp.merge_tasks(stored, [fresh], {fresh["id"]}, "long") if t["slot"] == "fix")
    assert row["title"] == OLD


def test_a_step_that_is_not_the_objective_keeps_its_stored_copy():
    pick = {"id": "game:X", "slot": "new", "title": "A new title", "reason_code": "focus"}
    stored = [{**pick, "title": "The title it was built with"}]
    row = next(t for t in dp.merge_tasks(stored, [pick], set(), "long") if t["slot"] == "new")
    assert row["title"] == "The title it was built with"


# ---------------------------------------------------------- the write path
def test_a_new_reading_writes_the_first_whole_sentence_as_its_title():
    idea = ("Before launching an attack, look for the opponent's forcing checks and captures. "
            "Then ask which of your pieces they hit. In this position, the king is vulnerable.")
    tries = cr_read.objective_words({"teach_first": {"idea": idea},
                                     "talk": {"takeaway": "What can they check or take next?"}})
    assert tries[0] == {"title": "Before launching an attack, look for the opponent's forcing checks and captures",
                        "what_to_do": "Then ask which of your pieces they hit. What can they check or take next?"}
    assert tries[-1] == {"title": tries[0]["title"], "what_to_do": ""}


@pytest.mark.asyncio
async def test_a_new_reading_stores_a_short_title():
    reading = {**STORED, "teach_first": {**STORED["teach_first"],
                                         "idea": "check what their last move changed. Here the knight on d4 is loose."}}
    db = _DB()
    topic = await cr_read.lead_from_reading(db, UID, reading, now=T0)
    doc = next(d for d in await cr.read_topics(db, UID) if d["topic_key"] == topic)
    assert doc["objective_words"]["title"] == "Check what their last move changed"
