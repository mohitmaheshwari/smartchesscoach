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
async def test_a_clock_lead_is_taught_by_the_clock_note_when_his_games_back_a_habit():
    """S11-shaped: the clock objective, the clock note's habit (9F), checked
    game by game by the watch; its step is the play row."""
    db = _DB()
    await _write(db, "need:endgame_clock", "repair", "seen", kind="does_not_apply", lead=True,
                 title="Reach the endgame with time left", teach={"habit": "clock"})
    assert co.choose_lead(TODAY, await _topics(db), T0, {})[0] == TODAY       # no habit his games back
    habit = {"habit": "twice_your_time", "line": "Next game: when they have twice your time, stop hunting "
                                                 "for the best move. Play safe moves fast."}
    lead, change = co.choose_lead(TODAY, await _topics(db), T0, {"clock_habit": habit})
    assert lead["activity"]["slot"] == "play" and lead["activity"]["habit"] == "twice_your_time"
    task = dp.objective_task(lead, 1895, {"play:coach"})                       # played yesterday: still shown
    assert task["slot"] == "play" and task["id"] == "play:coach"
    assert task["text"] == ("This is part of what we are working on: reach the endgame with time left. "
                            + habit["line"])


def test_a_teach_habit_must_be_the_clock():
    with pytest.raises(co.ObjectiveRefused, match="bad teach habit"):
        co.check_objective("need:x", strand="repair", status="suspected", kind="other",
                           proposed_by="coach_pass", words={"title": "X"}, teach={"habit": "patience"})


@pytest.mark.asyncio
async def test_the_clock_is_read_only_when_a_clock_objective_could_lead(monkeypatch):
    from services import both_sides_review as bsr
    calls = []

    async def habit(db, uid):
        calls.append(uid)
        return None
    monkeypatch.setattr(bsr, "clock_habit_for", habit)
    db = _DB()
    await _write(db, "lesson:steps:threats", "repair", "seen", lead=True)
    assert await co._lead_context(db, UID, await _topics(db)) == {} and calls == []
    await _write(db, "time_management", "repair", "seen", kind="does_not_apply", lead=True,
                 when=T0 + timedelta(days=1))
    assert await co._lead_context(db, UID, await _topics(db)) == {"clock_habit": None} and calls == [UID]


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
    assert await csr._focus_key(_DB(), UID) == "lesson:steps:threats"


@pytest.mark.asyncio
async def test_the_day_card_names_the_coachs_lead(monkeypatch):
    async def lead(db, uid, **kw):
        return {"topic_key": "lesson:steps:threats", "title": "Answer the threat to your king first",
                "chosen_from": "coach_lead"}
    monkeypatch.setattr(co, "lead_objective", lead)
    said, habits, objective = await dp._beginner_inputs(_DB(), UID)
    assert objective == "Answer the threat to your king first"
