"""Step 9C phase 2: the week's lead (rule Y plus a guard) and its day-card step.

Signed by Mohit 17 Dec (9C_scope.md): the lead is the coach's lead objective
when it is seen, or suspected with checking items ready, AND a built teaching
activity reaches it from its strand's slot; else today's answer. At most one
change a week, marked by an objective_lead event.
"""
from datetime import date, timedelta

import pytest

from services import coaching_objective as co
from services import coaching_relationship as cr
from services import daily_plan as dp
from tests.test_coaching_relationship_read import T0, UID
from tests.test_objectives_picker import _DB

TODAY = {"topic_key": "piece_safety", "what_to_do": "Check what your move leaves undefended.",
         "title": "Keeping your pieces safe", "since": None, "chosen_from": "focus"}
ITEMS = [{"ref": {"kind": "lesson", "id": f"rook_endings:{n}"}, "if_right": "drop", "if_wrong": "confirm",
          "url": f"/check/rook_endings/{n}"} for n in ("own_game", "philidor_defence", "lucena_moment")]


async def _write(db, topic, strand, status, kind="does_not_notice", title="T", when=T0, **kw):
    if status == "seen":
        kw.setdefault("evidence", [{"kind": "game_move", "id": "G-1:m30"}])
    return await co.write_objective(db, UID, topic, strand=strand, status=status, kind=kind,
                                    words={"title": title}, proposed_by="coach_pass", now=when, **kw)


async def _topics(db):
    return await cr.read_topics(db, UID)


@pytest.mark.asyncio
async def test_no_stored_objective_keeps_todays_answer_and_writes_nothing():
    lead, change = co.choose_lead(TODAY, [], T0)
    assert lead == TODAY and change is None


@pytest.mark.asyncio
async def test_a_seen_coach_lead_with_a_lesson_leads():
    """S04-shaped: seen Repair on steps:threats, a First Steps class teaches it."""
    db = _DB()
    await _write(db, "lesson:steps:threats", "repair", "seen", title="Answer the threat to your king first",
                 lead=True)
    lead, change = co.choose_lead(TODAY, await _topics(db), T0)
    assert lead["chosen_from"] == "coach_lead" and lead["topic_key"] == "lesson:steps:threats"
    assert lead["activity"] == {"slot": "fix", "kind": "lesson", "idea": "steps:threats"}
    assert change == {"topic_key": "lesson:steps:threats", "strand": "repair"}


@pytest.mark.asyncio
async def test_a_coach_lead_with_nothing_built_falls_back_to_today():
    """S07/S11-shaped: a need: with no lesson and no checking items."""
    db = _DB()
    await _write(db, "need:endgame_clock", "repair", "seen", kind="does_not_apply", lead=True)
    lead, change = co.choose_lead(TODAY, await _topics(db), T0)
    assert lead == TODAY and change is None


@pytest.mark.asyncio
async def test_a_teach_pointer_makes_a_need_teachable():
    db = _DB()
    await _write(db, "need:look_before_attacking", "repair", "seen", lead=True, teach={"idea": "steps:threats"})
    lead, _ = co.choose_lead(TODAY, await _topics(db), T0)
    assert lead["chosen_from"] == "coach_lead" and lead["activity"]["idea"] == "steps:threats"


def test_a_teach_pointer_must_be_a_map_id():
    with pytest.raises(co.ObjectiveRefused, match="bad teach idea"):
        co.check_objective("need:x", strand="repair", status="suspected", kind="other",
                           proposed_by="coach_pass", words={"title": "X"}, teach={"idea": "look first"})


@pytest.mark.asyncio
async def test_a_develop_lead_needs_the_row_kind_that_teaches_it():
    """The Develop row is merged (develop-row-147): one develop slot. A
    Develop lead passes only when it names the row kind that teaches it."""
    assert "develop" in dp.SLOT_ORDER
    db = _DB()
    await _write(db, "need:forcing_moves_when_ahead", "develop", "seen", lead=True, title="See the forcing moves")
    assert co.choose_lead(TODAY, await _topics(db), T0)[0] == TODAY
    await _write(db, "need:forcing_moves_when_ahead", "develop", "seen", lead=True, title="See the forcing moves",
                 teach={"develop": "calculation"})
    lead, change = co.choose_lead(TODAY, await _topics(db), T0)
    assert lead["activity"] == {"slot": "develop", "kind": "develop", "develop": "calculation"}
    assert change == {"topic_key": "need:forcing_moves_when_ahead", "strand": "develop"}
    day = date(2026, 12, 17)
    task = dp.objective_task(lead, 1500, (), day, [])
    assert task["slot"] == "develop" and task["url"] == "/calculation-test"
    assert task["id"] == f"develop:calculation:{dp.week_days(day)[0].isoformat()}"
    assert task["text"].startswith("This is part of what we are working on: see the forcing moves.")
    done = [{"day": day.isoformat(), "tasks": [{"slot": "develop", "done_at": T0}]}]
    assert dp.objective_task(lead, 1500, (), day, done) is None          # once a week, like the row


def test_a_develop_pointer_must_name_a_row_kind():
    lead = {"strand": "develop", "status": "seen", "topic_key": "need:x", "teach": {"develop": "chess_vision"}}
    assert co.activity_of(lead) is None


@pytest.mark.asyncio
async def test_a_clock_lead_is_named_but_not_led():
    """S11-shaped (teach habit clock) and S07-shaped (time_management): the
    clock note names the problem; it does not teach it (Mohit, 17 Dec:
    teaching needs practice, feedback and a game review). The objective stays
    the coach's lead objective, but today's answer leads and no event is
    written."""
    for topic, teach in (("need:endgame_clock", {"habit": "clock"}), ("time_management", None)):
        db = _DB()
        await _write(db, topic, "repair", "seen", kind="does_not_apply", lead=True,
                     title="Reach the endgame with time left", teach=teach)
        topics = await _topics(db)
        assert co.coach_lead_of(topics)["topic_key"] == topic
        assert co.activity_of(co.coach_lead_of(topics)) is None
        assert co.choose_lead(TODAY, topics, T0) == (TODAY, None)


def test_nothing_on_the_card_pretends_to_teach_the_clock():
    lead = {"chosen_from": "coach_lead", "topic_key": "time_management", "title": "Keep time for the end",
            "activity": {"slot": "play", "kind": "clock_habit", "habit": "twice_your_time", "line": "Play fast."}}
    assert dp.objective_task(lead, 1500) is None


def test_a_clock_objective_with_a_real_lesson_leads_by_the_lesson():
    """Only the clock note is ruled out: a built lesson is practice."""
    obj = {"strand": "repair", "status": "seen", "topic_key": "time_management", "teach": {"idea": "steps:threats"}}
    assert co.activity_of(obj) == {"slot": "fix", "kind": "lesson", "idea": "steps:threats"}


def test_a_teach_habit_must_be_the_clock():
    with pytest.raises(co.ObjectiveRefused, match="bad teach habit"):
        co.check_objective("need:x", strand="repair", status="suspected", kind="other",
                           proposed_by="coach_pass", words={"title": "X"}, teach={"habit": "patience"})


@pytest.mark.asyncio
async def test_a_suspected_lead_needs_items_the_app_serves():
    db = _DB()
    bare = [{k: v for k, v in i.items() if k != "url"} for i in ITEMS]
    await _write(db, "lesson:investigate:rook_endings", "learn", "suspected", kind="does_not_know",
                 lead=True, investigate=bare)
    assert co.choose_lead(TODAY, await _topics(db), T0)[0] == TODAY
    await _write(db, "lesson:investigate:rook_endings", "learn", "suspected", kind="does_not_know",
                 lead=True, investigate=ITEMS)
    lead, change = co.choose_lead(TODAY, await _topics(db), T0)
    assert lead["activity"]["kind"] == "checking_items" and lead["activity"]["of"] == 3
    assert change == {"topic_key": "lesson:investigate:rook_endings", "strand": "learn"}


def test_an_item_url_is_a_path_on_this_site():
    for bad in ("https://evil.example/x", "//evil.example", "javascript:alert(1)"):
        with pytest.raises(co.ObjectiveRefused, match="bad item url"):
            co.check_objective("need:x", strand="learn", status="suspected", kind="does_not_know",
                               proposed_by="coach_pass", words={"title": "X"},
                               investigate=[{"ref": {"kind": "lesson", "id": "a"}, "url": bad}])


@pytest.mark.asyncio
async def test_the_lead_changes_at_most_once_a_week():
    db = _DB()
    await _write(db, "lesson:steps:threats", "repair", "seen", lead=True, when=T0)
    _, change = co.choose_lead(TODAY, await _topics(db), T0)
    await cr.record(db, UID, change["topic_key"], "objective_lead", "objectives", now=T0, strand=change["strand"])
    # Two days later the coach names a new lead, which also holds.
    await _write(db, "lesson:theme:fork", "learn", "seen", lead=True, when=T0 + timedelta(days=2))
    lead, change = co.choose_lead(TODAY, await _topics(db), T0 + timedelta(days=2))
    assert lead["topic_key"] == "lesson:steps:threats" and change is None
    lead, change = co.choose_lead(TODAY, await _topics(db), T0 + timedelta(days=8))
    assert lead["topic_key"] == "lesson:theme:fork"
    assert change == {"topic_key": "lesson:theme:fork", "strand": "learn"}


@pytest.mark.asyncio
async def test_a_held_lead_the_evidence_dropped_is_let_go_inside_the_week():
    db = _DB()
    await _write(db, "lesson:investigate:rook_endings", "learn", "suspected", kind="does_not_know",
                 lead=True, investigate=ITEMS, when=T0)
    await cr.record(db, UID, "lesson:investigate:rook_endings", "objective_lead", "objectives", now=T0,
                    strand="learn")
    await cr.record(db, UID, "lesson:investigate:rook_endings", "objective_dropped", "objectives",
                    now=T0 + timedelta(days=1), strand="learn", kind="does_not_know")
    lead, change = co.choose_lead(TODAY, await _topics(db), T0 + timedelta(days=1))
    assert lead == TODAY
    assert change == {"topic_key": "piece_safety", "strand": "repair"}


@pytest.mark.asyncio
async def test_objectives_records_a_change_once(monkeypatch):
    async def today(db, uid):
        return dict(TODAY)
    monkeypatch.setattr(co, "active_objective", today)
    db = _DB()
    await _write(db, "lesson:steps:threats", "repair", "seen", lead=True)
    out = await co.objectives(db, UID, now=T0, write=False)
    assert out["lead_rule"] == "coach" and out["lead_today"] == TODAY
    assert co.last_lead(await _topics(db)) is None                     # a read wrote nothing
    for _ in range(2):
        await co.objectives(db, UID, now=T0 + timedelta(hours=1), write=True)
    leads = [e for d in await _topics(db) for e in d.get("events") or [] if e["type"] == "objective_lead"]
    assert len(leads) == 1 and leads[0]["strand"] == "repair"


@pytest.mark.asyncio
async def test_the_next_checking_item_is_the_days_step():
    from services import answer_memory as am
    db = _DB()
    await _write(db, "lesson:investigate:rook_endings", "learn", "suspected", kind="does_not_know",
                 lead=True, investigate=ITEMS, decide={"confirm_at": 2, "drop_at": 2}, title="Rook endings")
    lead, _ = co.choose_lead(TODAY, await _topics(db), T0)
    task = dp.objective_task(lead, 1895)
    assert task["slot"] == "new" and task["url"] == "/check/rook_endings/own_game"
    assert task["text"] == "Position 1 of 3. This is part of what we are working on: rook endings."
    await am.record_answer(db, UID, "lesson:investigate:rook_endings", item_id="rook_endings:own_game",
                           correct=False, help_state="none", surface=am.FIND_SURFACE, ref_kind="solve_attempt",
                           now=T0 + timedelta(hours=1))
    lead, _ = co.choose_lead(TODAY, await _topics(db), T0 + timedelta(hours=1))
    task = dp.objective_task(lead, 1895)
    assert task["url"] == "/check/rook_endings/philidor_defence" and task["text"].startswith("Position 2 of 3.")


def test_todays_answer_gives_no_lead_step():
    assert dp.objective_task(TODAY, 1500) is None


def test_a_done_lesson_step_gives_the_slot_back():
    lead = {"chosen_from": "coach_lead", "topic_key": "lesson:steps:threats", "title": "Answer the threat",
            "activity": {"slot": "fix", "kind": "lesson", "idea": "steps:threats"}}
    assert dp.objective_task(lead, 1500)["id"] == "steps:threats"
    assert dp.objective_task(lead, 1500, done={"steps:threats"}) is None


def test_the_lead_step_takes_its_slot_and_the_rest_keep_their_order():
    file = {"rating": 1500, "plan": {"steps": []}, "last_game": {}}
    base = dp.build_tasks(file, {}, [], date(2026, 12, 17))
    lead_task = {"id": "steps:threats", "kind": "steps", "title": "See what they attack", "slot": "fix",
                 "objective": "lesson:steps:threats"}
    got = dp.build_tasks(file, {}, [], date(2026, 12, 17), lead_task=lead_task)
    assert got[0]["id"] == "steps:threats" and got[0]["slot"] == "fix"
    assert [t["slot"] for t in got][1:] == [t["slot"] for t in base if t["slot"] != "fix"]
    new_task = {**lead_task, "id": "objective:x:a", "slot": "new"}
    got = dp.build_tasks(file, {}, [], date(2026, 12, 17), lead_task=new_task)
    assert [t["id"] for t in got if t["slot"] == "new"] == ["objective:x:a"]
    assert dp.build_tasks(file, {}, [], date(2026, 12, 17), lead_task=None) == base


# ------------------------------------------------------------ item 10: moved readers
@pytest.mark.asyncio
async def test_game_review_selects_on_the_weeks_lead(monkeypatch):
    from services import coach_selected_review_service as csr

    async def lead(db, uid, **kw):
        return {"topic_key": "lesson:steps:threats", "chosen_from": "coach_lead"}
    monkeypatch.setattr(co, "lead_objective", lead)
    # (b), approved 17 Dec: a coach lead boosts on its stored detector key
    # only; with none, no boost, and never today's answer.
    assert await csr._focus_key(_DB(), UID) == ""

    async def keyed(db, uid, **kw):
        return {"topic_key": "lesson:steps:threats", "chosen_from": "coach_lead",
                "detector_key": "piece_safety:threat_ignored"}
    monkeypatch.setattr(co, "lead_objective", keyed)
    assert await csr._focus_key(_DB(), UID) == "piece_safety:threat_ignored"

    async def today(db, uid, **kw):
        return dict(TODAY)
    monkeypatch.setattr(co, "lead_objective", today)
    assert await csr._focus_key(_DB(), UID) == "piece_safety"


@pytest.mark.asyncio
async def test_the_day_card_names_the_coachs_lead(monkeypatch):
    async def lead(db, uid, **kw):
        return {"topic_key": "lesson:steps:threats", "title": "Answer the threat to your king first",
                "chosen_from": "coach_lead"}
    monkeypatch.setattr(co, "lead_objective", lead)
    said, habits, objective = await dp._beginner_inputs(_DB(), UID)
    assert objective == "Answer the threat to your king first"


# ------------------------------------------------------------ option A: the lead's step is never cut
def _row(i, slot, **kw):
    return {"id": i, "slot": slot, **kw}


def test_the_leads_step_below_the_cut_takes_the_last_shown_row():
    tasks = [_row("f", "fix"), _row("n", "new"), _row("d", "develop"), _row("o", "play", lead=True)]
    assert [t["id"] for t in dp.shown({"tasks": tasks, "size": "normal"})] == ["f", "n", "o"]
    assert [t["id"] for t in dp.shown({"tasks": tasks, "size": "short"})] == ["f", "o"]
    assert [t["id"] for t in dp.shown({"tasks": tasks, "size": "long"})] == ["f", "n", "d", "o"]


def test_the_lead_never_hides_a_row_he_touched():
    tasks = [_row("f", "fix"), _row("n", "new"), _row("d", "develop", done_at=T0), _row("o", "play", lead=True)]
    assert [t["id"] for t in dp.shown({"tasks": tasks, "size": "normal"})] == ["f", "o", "d"]
    doc = {"tasks": [_row("f", "fix", done_at=T0), _row("n", "new"), _row("d", "develop"), _row("o", "play", lead=True)],
           "size": "normal", "session": {"activity": "n", "done": ["d"]}}
    assert [t["id"] for t in dp.shown(doc)] == ["f", "n", "d"]           # all touched: the card stays
    assert dp.day_state(doc) == "part"


def test_a_card_without_a_lead_is_cut_as_before():
    tasks = [_row("f", "fix"), _row("n", "new"), _row("d", "develop"), _row("p", "play")]
    assert dp.shown({"tasks": tasks, "size": "normal"}) == tasks[:3]


def test_a_new_weeks_first_card_still_shows_the_leads_step():
    """WELCOME, 14 Dec (a Monday): the new week brought back a FIX row and the
    lead's play-row step fell off a normal card."""
    monday = date(2026, 12, 14)
    assert monday.weekday() == 0
    file = {"rating": 1500, "last_game": {},
            "plan": {"steps": [{"key": "s1", "title": "Answer threats",
                                "work": {"find": [{"ref": "r1", "url": "/game/g1?ply=30"}]}}]}}
    lead_task = {"id": "objective:need:x:i1", "kind": "check", "action": "open", "slot": "play",
                 "title": "Check this", "url": "/check/x/1", "objective": "need:x"}
    tasks = dp.build_tasks(file, {}, [], monday, lead_task=lead_task)
    assert tasks[0]["slot"] == "fix" and len(tasks) > dp.SIZES["normal"]
    card = dp.shown({"tasks": tasks, "size": "normal"})
    assert len(card) == dp.SIZES["normal"] and card[0]["slot"] == "fix"
    assert "objective:need:x:i1" in [t["id"] for t in card]
    payload = dp.payload({"day": monday.isoformat(), "tasks": tasks, "size": "normal"}, [], monday)
    assert "objective:need:x:i1" in [t["id"] for t in payload["tasks"]]


def test_a_repick_keeps_the_lead_mark_with_todays_pick():
    stored = [_row("f", "fix"), _row("n", "new"), _row("d", "develop"), _row("o", "play")]
    fresh = [_row("f", "fix"), _row("n", "new"), _row("d", "develop"), _row("o", "play", lead=True)]
    got = dp.merge_tasks(stored, fresh, set(), "normal")
    assert got[-1].get("lead") is True
    got = dp.merge_tasks(fresh, stored, set(), "normal")
    assert "lead" not in got[-1]


# ------------------------------------------------------------ (b) the detector key Game Review boosts on
def _obs(db, gid, move, pattern, subtype=None):
    db.move_observations.docs.append({"user_id": UID, "game_id": gid, "move_number": move,
                                      "missed_pattern": pattern, "subtype": subtype})


@pytest.mark.asyncio
async def test_the_detector_key_is_what_most_of_its_moves_carry():
    db = _DB()
    _obs(db, "G-1", 30, "piece_safety", "threat_ignored")
    _obs(db, "G-2", 12, "piece_safety", "threat_ignored")
    _obs(db, "G-3", 40, "missed_tactic", "missed_mate")
    ev = [{"kind": "game_move", "id": i} for i in ("G-1:m30", "G-2:m12", "G-3:m40")]
    obj = await _write(db, "need:keep_the_lead", "repair", "seen", evidence=ev)
    assert obj["detector_key"] == "piece_safety:threat_ignored"


@pytest.mark.asyncio
async def test_one_move_or_no_majority_gives_no_key():
    db = _DB()
    _obs(db, "G-1", 30, "piece_safety", "threat_ignored")
    _obs(db, "G-2", 12, "missed_tactic", "missed_mate")
    _obs(db, "G-3", 8, "missed_tactic", "missed_mate")
    _obs(db, "G-4", 9, "piece_safety", "threat_ignored")
    one = await _write(db, "need:a", "repair", "seen", evidence=[{"kind": "game_move", "id": "G-1:m30"}])
    assert one["detector_key"] is None                                   # an example, not a pattern
    ev = [{"kind": "game_move", "id": i} for i in ("G-1:m30", "G-2:m12", "G-3:m8", "G-4:m9")]
    tie = await _write(db, "need:b", "repair", "seen", evidence=ev)
    assert tie["detector_key"] is None                                   # two and two: no "most"


@pytest.mark.asyncio
async def test_a_clock_objective_never_gets_a_detector_key():
    db = _DB()
    _obs(db, "G-1", 30, "missed_tactic", "missed_mate")
    _obs(db, "G-2", 12, "missed_tactic", "missed_mate")
    ev = [{"kind": "game_move", "id": i} for i in ("G-1:m30", "G-2:m12")]
    obj = await _write(db, "time_management", "repair", "seen", kind="does_not_apply", evidence=ev)
    assert obj["detector_key"] is None
    obj = await _write(db, "need:clock", "repair", "seen", kind="does_not_apply", evidence=ev, teach={"habit": "clock"})
    assert obj["detector_key"] is None


@pytest.mark.asyncio
async def test_more_evidence_writes_the_key_again():
    db = _DB()
    _obs(db, "G-1", 30, "piece_safety", "simple_hang")
    _obs(db, "G-2", 12, "piece_safety", "simple_hang")
    assert (await _write(db, "need:look_first", "repair", "seen"))["detector_key"] is None   # G-1:m30 only
    assert await co.add_evidence(db, UID, "need:look_first", [{"kind": "game_move", "id": "G-1:m30"},
                                                              {"kind": "game_move", "id": "G-2:m12"}]) == 1
    obj = co.objective_of((await _topics(db))[0])
    assert obj["detector_key"] == "piece_safety:simple_hang"


@pytest.mark.asyncio
async def test_the_coach_lead_carries_its_key_to_game_review():
    db = _DB()
    _obs(db, "G-1", 30, "piece_safety", "threat_ignored")
    _obs(db, "G-2", 12, "piece_safety", "threat_ignored")
    ev = [{"kind": "game_move", "id": i} for i in ("G-1:m30", "G-2:m12")]
    await _write(db, "lesson:steps:threats", "repair", "seen", lead=True, evidence=ev,
                 title="Answer the threat to your king first")
    lead, _ = co.choose_lead(TODAY, await _topics(db), T0)
    assert lead["detector_key"] == "piece_safety:threat_ignored"


def test_the_review_header_names_the_lead_in_its_words():
    from services import coach_selected_review_service as csr
    candidate = {"game_id": "g1", "focus_match": True, "game": {}, "chapters": [], "game_arc": "x"}
    doc = {"prescription_id": "p1", "focus_title": "Answer the threat to your king first", "resume": {}}
    head = csr.public_prescription(doc, candidate)["reason"]["headline"]
    assert head == "I picked this game for what we are working on: answer the threat to your king first."
    assert csr.public_prescription({**doc, "focus_title": ""}, candidate)["reason"]["headline"] == \
        "I picked this game for your current lesson."
    assert csr.public_prescription(doc, {**candidate, "focus_match": False})["reason"]["headline"] == \
        "I found a game worth understanding."


# ------------------------------------------------------------ the check goes on past item 1 (CURRICULUM, 17 Dec)
@pytest.mark.asyncio
async def test_answer_item_one_then_the_card_serves_item_two():
    """Item 1 answered with help leaves no vote (only an answer alone votes),
    and its row was done yesterday: the card must serve item 2, not stop."""
    from services import answer_memory as am
    db = _DB()
    await _write(db, "lesson:investigate:rook_endings", "learn", "suspected", kind="does_not_know",
                 lead=True, investigate=ITEMS, decide={"confirm_at": 2, "drop_at": 2}, title="Rook endings")
    lead, _ = co.choose_lead(TODAY, await _topics(db), T0)
    first = dp.objective_task(lead, 1895)
    assert first["id"] == "objective:lesson:investigate:rook_endings:rook_endings:own_game"
    await am.record_answer(db, UID, "lesson:investigate:rook_endings", item_id="rook_endings:own_game",
                           correct=True, help_state="hint", surface=am.FIND_SURFACE, ref_kind="solve_attempt",
                           now=T0 + timedelta(hours=1))
    lead, _ = co.choose_lead(TODAY, await _topics(db), T0 + timedelta(days=1))
    assert [i["id"] for i in lead["activity"]["items"]][0] == "rook_endings:own_game"     # no vote kept
    history = [{"day": "2026-12-16", "tasks": [{**first, "done_at": T0 + timedelta(hours=1)}]}]
    task = dp.objective_task(lead, 1895, dp.done_ids_all(history))
    assert task["url"] == "/check/rook_endings/philidor_defence"
    assert task["text"].startswith("Position 2 of 3.")
    assert task["slot"] == "new"


def test_every_item_done_with_no_verdict_gives_the_slot_back():
    lead = {"chosen_from": "coach_lead", "topic_key": "lesson:investigate:x", "title": "X",
            "activity": {"slot": "new", "kind": "checking_items", "of": 2,
                         "items": [{"id": "a", "url": "/check/x/a"}, {"id": "b", "url": "/check/x/b"}]}}
    assert dp.objective_task(lead, 1500, {"objective:lesson:investigate:x:a"})["url"] == "/check/x/b"
    assert dp.objective_task(lead, 1500, {"objective:lesson:investigate:x:a",
                                          "objective:lesson:investigate:x:b"}) is None
