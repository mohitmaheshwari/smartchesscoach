"""Locks for the coach's relationship memory (services/coaching_relationship.py).

Most tests here are negative, because the brief's failure modes are claims
that did not happen: absence counted as improvement, a coach game or a hinted
move counted as independent, an event the student never did, an answer
copied into a second store.
"""
from datetime import datetime, timedelta, timezone

import pytest

from services import coaching_relationship as cr

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)


def _game(gid, day, platform="lichess", rated=True, colour="white"):
    return {"game_id": gid, "platform": platform, "rated": rated, "user_color": colour,
            "played_at_utc": NOW - timedelta(days=10 - day)}


def _threat(gid, ply, handled, colour="white"):
    return {"game_id": gid, "ply": ply, "color": colour,
            "responded_to_threat": handled, "ignored_opponent_threat": not handled}


def _quiet(gid, ply):
    return {"game_id": gid, "ply": ply, "color": "white",
            "responded_to_threat": False, "ignored_opponent_threat": False}


# ------------------------------------------------------------------ events

def test_event_carries_no_free_text_answer_or_score():
    ev = cr.make_event("responded", NOW, "home_2", ref={"kind": "reflection", "id": "r1"},
                       answer="plan")
    assert set(ev) == {"type", "at", "surface", "ref", "answer"}
    with pytest.raises(ValueError):
        cr.make_event("responded", NOW, "home_2", answer="I wanted to attack his king")


def test_unknown_event_and_understood_are_refused():
    for bad in ("understood", "learned", "mastered"):
        with pytest.raises(ValueError):
            cr.make_event(bad, NOW, "home_2")


def test_page_may_send_only_what_a_page_can_know():
    assert "seen" in cr.CLIENT_EVENTS and "postponed" in cr.CLIENT_EVENTS
    for server_only in ("presented", "responded", "practice_completed", "applied",
                        "improving", "resolved", "advice_given"):
        assert server_only not in cr.CLIENT_EVENTS


def test_presented_is_not_seen_and_state_follows_events():
    events = [cr.make_event("discovered", NOW, "home_2"),
              cr.make_event("selected", NOW, "home_2", pick="new_concern"),
              cr.make_event("presented", NOW, "home_2")]
    assert cr.state_of(events) == "presented"
    events.append(cr.make_event("seen", NOW, "home_2"))
    assert cr.state_of(events) == "seen"


def test_topic_keys():
    assert cr.valid_topic("piece_safety")
    assert cr.valid_topic("lesson:theme:fork")
    assert cr.valid_topic("lesson:skill:endgame_opposition")
    assert not cr.valid_topic("Piece Safety")
    assert not cr.valid_topic("lesson:")
    assert not cr.valid_topic({"$ne": 1})


# ------------------------------------------------------------------ chances

def test_chance_fields_per_topic():
    assert cr.chance_outcome("opponent_threats", _threat("g", 1, True)) == "handled"
    assert cr.chance_outcome("opponent_threats", _threat("g", 1, False)) == "missed"
    assert cr.chance_outcome("opponent_threats", _quiet("g", 1)) is None
    # Their threats are any newly attacked piece, not the king: king_safety
    # counts nothing until a king-only field exists (coordinator, 15 Dec).
    assert cr.chance_outcome("king_safety", _threat("g", 1, True)) is None
    assert cr.chance_outcome("king_safety", _threat("g", 1, False)) is None
    assert not cr.chance_field_exists("king_safety")
    assert cr.chance_field_exists("opponent_threats")
    row = {"destination_safety_exact": {"eligible": True, "outcome": "miss"}}
    assert cr.chance_outcome("piece_safety", row) == "missed"
    assert cr.chance_outcome("piece_safety", {"destination_safety_exact": {"eligible": False}}) is None
    fork = {"tactic_opportunity": {"fork": {"eligible": True, "fires": False},
                                   "skewer": {"eligible": False, "fires": False}}}
    assert cr.chance_outcome("missed_tactic", fork) == "handled"
    assert cr.chance_outcome("fork", fork) == "handled"
    assert cr.chance_outcome("skewer", fork) is None
    assert cr.chance_outcome("pawn_structure", fork) is None
    assert not cr.chance_field_exists("pawn_structure")


def test_only_the_students_own_moves_count():
    games = [_game("g1", 1, colour="white")]
    rows = [_threat("g1", 10, False, colour="black"), _threat("g1", 11, True)]
    found = cr.chances("opponent_threats", games, rows)
    assert [c["ply"] for c in found] == [11]


# ------------------------------------------------------------------ judging

def test_no_chances_is_never_improvement_however_many_games():
    games = [_game(f"g{i}", i) for i in range(9)]
    rows = [_quiet(f"g{i}", 5) for i in range(9)]
    v = cr.judge(cr.chances("opponent_threats", games, rows))
    assert v["verdict"] == "no_chance"
    assert cr.events_for_verdict(v, "monitoring") == ["reassessed"]


def test_coach_game_is_never_applied():
    """Coordinator, 14 Dec: applied must be a rated game handled independently."""
    games = [_game("c1", 1, platform="coach"), _game("c2", 2, platform="chessguru")]
    rows = [_threat("c1", 7, True), _threat("c2", 9, True)]
    v = cr.judge(cr.chances("opponent_threats", games, rows))
    assert v["verdict"] == "no_chance" and v["latest_applied"] is None
    assert "applied" not in cr.events_for_verdict(v, "monitoring")


def test_unrated_game_is_never_applied_but_missing_flag_is_kept():
    games = [_game("u1", 1, rated=False), {**_game("cc", 2), "rated": None}]
    del games[1]["rated"]
    rows = [_threat("u1", 7, True), _threat("cc", 9, True)]
    v = cr.judge(cr.chances("opponent_threats", games, rows))
    assert v["handled"] == 1 and v["latest_applied"]["game_id"] == "cc"


def test_applied_repeated_mixed():
    games = [_game("g1", 1), _game("g2", 2)]
    assert cr.judge(cr.chances("opponent_threats", games, [_threat("g1", 5, True)]))["verdict"] == "applied"
    assert cr.judge(cr.chances("opponent_threats", games, [_threat("g1", 5, False)]))["verdict"] == "repeated"
    v = cr.judge(cr.chances("opponent_threats", games, [_threat("g1", 5, True), _threat("g2", 8, False)]))
    assert v["verdict"] == "mixed"
    assert v["latest_applied"]["game_id"] == "g1" and v["latest_missed"]["game_id"] == "g2"


def test_improving_needs_a_before_to_compare_with():
    games = [_game("g1", 5), _game("g2", 6)]
    since = cr.chances("opponent_threats", games, [_threat("g1", 5, True), _threat("g1", 9, True),
                                              _threat("g2", 4, False)])
    assert cr.judge(since)["verdict"] == "mixed"
    old = [_game("o1", 1)]
    before = cr.chances("opponent_threats", old, [_threat("o1", 3, False), _threat("o1", 6, False)])
    assert cr.judge(since, before)["verdict"] == "improving"


def test_improving_needs_more_than_one_game():
    games = [_game("g1", 5)]
    since = cr.chances("opponent_threats", games, [_threat("g1", i, True) for i in (3, 5, 7)])
    before = cr.chances("opponent_threats", [_game("o1", 1)], [_threat("o1", 3, False)])
    assert cr.judge(since, before)["verdict"] == "applied"


def test_resolved_and_reopened():
    games = [_game(f"g{i}", i) for i in range(3)]
    rows = [_threat(f"g{i}", p, True) for i in range(3) for p in (3, 9)]
    v = cr.judge(cr.chances("opponent_threats", games, rows))
    assert v["verdict"] == "resolved" and "resolved" in cr.events_for_verdict(v, "monitoring")
    # A late miss stops it resolving.
    v2 = cr.judge(cr.chances("opponent_threats", games + [_game("g9", 9)], rows + [_threat("g9", 2, False)]))
    assert v2["verdict"] != "resolved"
    assert "reopened" in cr.events_for_verdict(v2, "resolved")


def test_the_decision_numbers_are_named_constants():
    for name in ("IMPROVING_MIN_CHANCES", "IMPROVING_MIN_GAMES", "RESOLVED_MIN_HANDLED",
                 "RESOLVED_MIN_GAMES", "RESOLVED_CLEAN_LAST"):
        assert isinstance(getattr(cr, name), int)


# ------------------------------------------------------------------ method

def test_two_students_same_mistake_different_activity():
    """Master §53: one lacks recognition, one knows it and calculated wrong."""
    lacks = cr.next_method(answer="missed", knows=False, practice_missed=3,
                           game_missed=3, line_wrong=False, methods_given=[])
    calc = cr.next_method(answer="unsure", knows=True, practice_missed=0,
                          game_missed=2, line_wrong=True, methods_given=[])
    assert lacks == "explain_idea" and calc == "play_out_the_line"


def test_knows_it_in_puzzles_misses_it_in_games_gets_no_more_puzzles():
    m = cr.next_method(answer=None, knows=True, practice_missed=0, game_missed=3,
                       line_wrong=False, methods_given=[])
    assert m == "own_game_positions"
    assert cr.knows_but_not_applying(True, 3) and not cr.knows_but_not_applying(False, 3)
    assert not cr.knows_but_not_applying(True, 1)


def test_same_lesson_never_a_third_time():
    m = cr.next_method(answer="missed", knows=False, practice_missed=2, game_missed=2,
                       line_wrong=False, methods_given=["explain_idea", "explain_idea"])
    assert m == "own_game_positions"


# ------------------------------------------------------------------ choosing

def _doc(key, events, watch=True):
    return {"topic_key": key, "events": events,
            "watch": {"since": NOW - timedelta(days=5)} if watch else None}


def _watched(key):
    return _doc(key, [cr.make_event("advice_given", NOW - timedelta(days=5), "home_2"),
                      cr.make_event("monitoring", NOW - timedelta(days=5), "home_2")])


def test_good_news_first_then_the_miss():
    v = cr.judge(cr.chances("opponent_threats", [_game("g1", 1), _game("g2", 2)],
                            [_threat("g1", 5, True), _threat("g2", 8, False)]))
    pick = cr.choose_next(now=NOW, topics=[_watched("opponent_threats")], verdicts={"opponent_threats": v},
                          new_games=2)
    assert pick["pick"] == "follow_up_applied"
    assert pick["moment"]["game_id"] == "g1" and pick["also"]["game_id"] == "g2"


def test_good_news_with_no_miss_of_its_own_then_a_new_miss():
    # S11 journey, D4: every threat answered, so the follow-up has no miss of
    # its own; the good news is said, then the new games' first real miss.
    v = cr.judge(cr.chances("opponent_threats", [_game("g1", 1), _game("g2", 2)],
                            [_threat("g1", 5, True), _threat("g2", 8, True)]))
    live = [{"game_id": "g2", "ply": 31, "pattern": "piece_safety"}]
    pick = cr.choose_next(now=NOW, topics=[_watched("opponent_threats")], verdicts={"opponent_threats": v},
                          new_games=2, moments=live)
    assert pick["pick"] == "follow_up_applied" and pick["topic_key"] == "opponent_threats"
    assert pick["moment"]["game_id"] == "g2" and pick["moment"]["ply"] == 8     # the newest answered
    assert pick["also"] == live[0] and pick["reason"]["also_topic"] == "piece_safety"
    # Its own miss still comes first when there is one.
    v2 = cr.judge(cr.chances("opponent_threats", [_game("g1", 1), _game("g2", 2)],
                             [_threat("g1", 5, True), _threat("g2", 8, False)]))
    pick = cr.choose_next(now=NOW, topics=[_watched("opponent_threats")], verdicts={"opponent_threats": v2},
                          new_games=2, moments=live)
    assert pick["also"]["game_id"] == "g2" and pick["also"]["ply"] == 8
    assert pick["reason"]["also_topic"] == "opponent_threats"
    # Nothing to talk about: no `also`, as before.
    pick = cr.choose_next(now=NOW, topics=[_watched("opponent_threats")], verdicts={"opponent_threats": v},
                          new_games=2)
    assert pick["also"] is None and pick["reason"]["also_topic"] is None


def test_a_miss_carried_over_is_offered_with_no_new_game():
    # S11 journey, D5: no new games; a miss from a recent game no visit spoke
    # about (next_conversation filters the spoken ones) is still a lesson.
    carried = [{"game_id": "g4", "ply": 17, "pattern": "piece_safety"}]
    pick = cr.choose_next(now=NOW, topics=[], verdicts={}, new_games=0, moments=carried)
    assert pick["pick"] == "teaching_moment" and pick["moment"]["game_id"] == "g4"
    talked = _doc("piece_safety", [cr.make_event("discussed", NOW, "home_2",
                                                 ref=cr.move_ref("g4", 17))], watch=False)
    pick = cr.choose_next(now=NOW, topics=[talked], verdicts={}, new_games=0, moments=carried)
    assert pick["pick"] in ("look_back", "teach_new")


def test_with_no_new_game_an_unfinished_talk_comes_before_a_carried_miss():
    shown = _doc("opponent_threats", [cr.make_event("presented", NOW - timedelta(days=1), "home_2",
                                                    ref=cr.move_ref("g3", 9))], watch=False)
    carried = [{"game_id": "g4", "ply": 17, "pattern": "piece_safety"}]
    pick = cr.choose_next(now=NOW, topics=[shown], verdicts={}, new_games=0, moments=carried)
    assert pick["pick"] == "unfinished" and pick["moment"]["game_id"] == "g3"
    # With new games the moments still come first, as before.
    pick = cr.choose_next(now=NOW, topics=[shown], verdicts={}, new_games=1, moments=carried)
    assert pick["pick"] == "teaching_moment"


def test_not_the_newest_game_by_default():
    moments = [{"game_id": "new", "ply": 4, "pattern": "pawn_structure"},
               {"game_id": "old", "ply": 9, "pattern": "piece_safety"}]
    pick = cr.choose_next(now=NOW, topics=[], verdicts={}, new_games=2,
                          objective_key="piece_safety", moments=moments)
    assert pick["pick"] == "objective_moment" and pick["moment"]["game_id"] == "old"


def test_a_discussed_move_is_not_asked_again():
    talked = _doc("piece_safety", [cr.make_event("discussed", NOW, "home_2",
                                                 ref=cr.move_ref("old", 9))], watch=False)
    moments = [{"game_id": "old", "ply": 9, "pattern": "piece_safety"}]
    pick = cr.choose_next(now=NOW, topics=[talked], verdicts={}, new_games=1,
                          objective_key="piece_safety", moments=moments)
    assert pick["moment"] is None or pick["moment"].get("game_id") != "old"


def test_one_slip_is_not_a_new_concern_but_still_a_lesson():
    one = [{"game_id": "g1", "ply": 3, "pattern": "pawn_structure"}]
    pick = cr.choose_next(now=NOW, topics=[], verdicts={}, new_games=1, moments=one)
    assert pick["pick"] == "teaching_moment" and pick["moment"]["game_id"] == "g1"
    two = one + [{"game_id": "g2", "ply": 7, "pattern": "pawn_structure"}]
    pick = cr.choose_next(now=NOW, topics=[], verdicts={}, new_games=2, moments=two)
    assert pick["pick"] == "new_concern" and pick["topic_key"] == "pawn_structure"


def test_dismissed_topic_is_not_raised_as_a_concern():
    gone = _doc("pawn_structure", [cr.make_event("dismissed", NOW, "home_2")], watch=False)
    two = [{"game_id": "g1", "ply": 3, "pattern": "pawn_structure"},
           {"game_id": "g2", "ply": 7, "pattern": "pawn_structure"}]
    assert cr.choose_next(now=NOW, topics=[gone], verdicts={}, new_games=2, moments=two)["pick"] != "new_concern"


def test_no_new_games_unfinished_talk_carries_on():
    shown = _doc("piece_safety", [cr.make_event("presented", NOW - timedelta(days=1), "home_2",
                                                ref=cr.move_ref("g1", 12))], watch=False)
    pick = cr.choose_next(now=NOW, topics=[shown], verdicts={}, new_games=0)
    assert pick["pick"] == "unfinished" and pick["moment"] == {"game_id": "g1", "ply": 12}


def test_postponed_talk_is_not_pushed_again():
    shown = _doc("piece_safety", [cr.make_event("presented", NOW - timedelta(days=1), "home_2",
                                                ref=cr.move_ref("g1", 12)),
                                  cr.make_event("postponed", NOW - timedelta(hours=20), "home_2")],
                 watch=False)
    assert cr.choose_next(now=NOW, topics=[shown], verdicts={}, new_games=0)["pick"] == "teach_new"


def test_practice_waiting_is_offered_at_most_every_few_days():
    events = [cr.make_event("practice_assigned", NOW - timedelta(days=4), "home_2",
                            ref={"kind": "lesson", "id": "piece_safety"})]
    doc = _doc("piece_safety", events, watch=False)
    assert cr.choose_next(now=NOW, topics=[doc], verdicts={}, new_games=0)["pick"] == "practice_waiting"
    events.append(cr.make_event("selected", NOW - timedelta(days=1), "home_2", pick="practice_waiting"))
    assert cr.choose_next(now=NOW, topics=[doc], verdicts={}, new_games=0)["pick"] != "practice_waiting"


def test_without_new_games_nothing_is_invented():
    pick = cr.choose_next(now=NOW, topics=[_watched("opponent_threats")], verdicts={}, new_games=0)
    assert pick["pick"] == "look_back" and pick["moment"] is None
    assert cr.choose_next(now=NOW, topics=[], verdicts={}, new_games=0)["pick"] == "teach_new"


# ------------------------------------------------------------------ store

class _FakeCollection:
    def __init__(self):
        self.docs = {}

    async def find_one(self, query, projection=None):
        doc = self.docs.get((query["user_id"], query["topic_key"]))
        return dict(doc) if doc else None

    async def update_one(self, query, update, upsert=False):
        key = (query["user_id"], query["topic_key"])
        doc = self.docs.get(key)
        if doc is None:
            assert upsert
            doc = dict(update.get("$setOnInsert") or {})
            self.docs[key] = doc
        for k, v in (update.get("$set") or {}).items():
            if "." in k:
                a, b = k.split(".", 1)
                doc.setdefault(a, {})[b] = v
            else:
                doc[k] = v
        for k, v in (update.get("$push") or {}).items():
            doc.setdefault(k, []).extend(v["$each"])
            doc[k] = doc[k][v["$slice"]:]
        for k, v in (update.get("$addToSet") or {}).items():
            items = v["$each"] if isinstance(v, dict) and "$each" in v else [v]
            for it in items:
                if it not in doc.setdefault(k, []):
                    doc[k].append(it)


class _FakeDB(dict):
    def __getitem__(self, name):
        return self.setdefault(name, _FakeCollection())


@pytest.mark.asyncio
async def test_record_links_never_copies_and_advice_starts_the_watch():
    db = _FakeDB()
    await cr.record(db, "u1", "opponent_threats", "responded", "home_2", now=NOW,
                    ref={"kind": "reflection", "id": "home_2_x_s1q_u1"}, answer="missed")
    await cr.record(db, "u1", "opponent_threats", "discussed", "home_2", now=NOW,
                    ref={"kind": "reflection", "id": "home_2_x_s1q_u1"})
    doc = db[cr.COLLECTION].docs[("u1", "opponent_threats")]
    assert doc["links"] == [{"kind": "reflection", "id": "home_2_x_s1q_u1"}]
    assert not cr.on_watchlist(doc)
    await cr.record(db, "u1", "opponent_threats", "advice_given", "home_2", now=NOW)
    doc = db[cr.COLLECTION].docs[("u1", "opponent_threats")]
    assert cr.on_watchlist(doc) and doc["state"] == "monitoring"
    assert [e["type"] for e in doc["events"]][-2:] == ["advice_given", "monitoring"]
    # A second piece of advice does not restart the watch.
    later = NOW + timedelta(days=2)
    await cr.record(db, "u1", "opponent_threats", "advice_given", "home_2", now=later)
    assert db[cr.COLLECTION].docs[("u1", "opponent_threats")]["watch"]["since"] == NOW


@pytest.mark.asyncio
async def test_record_refuses_bad_topic_without_writing():
    db = _FakeDB()
    assert await cr.record(db, "u1", "Not A Key", "seen", "home_2", now=NOW) is None
    assert db[cr.COLLECTION].docs == {}


@pytest.mark.asyncio
async def test_resolved_topic_leaves_the_watchlist():
    db = _FakeDB()
    await cr.record(db, "u1", "opponent_threats", "advice_given", "home_2", now=NOW)
    await cr.record(db, "u1", "opponent_threats", "resolved", "watch", now=NOW + timedelta(days=9))
    assert not cr.on_watchlist(db[cr.COLLECTION].docs[("u1", "opponent_threats")])
    await cr.record(db, "u1", "opponent_threats", "reopened", "watch", now=NOW + timedelta(days=20))
    assert cr.on_watchlist(db[cr.COLLECTION].docs[("u1", "opponent_threats")])


@pytest.mark.asyncio
async def test_two_first_writes_at_once_keep_both_events():
    """The unique index makes the losing upsert raise; record retries once."""
    from pymongo.errors import DuplicateKeyError

    db = _FakeDB()
    coll = db[cr.COLLECTION]
    real = coll.update_one
    calls = {"n": 0}

    async def racing(query, update, upsert=False):
        calls["n"] += 1
        if calls["n"] == 1:
            await real(query, {"$setOnInsert": update["$setOnInsert"],
                               "$push": {"events": {"$each": [cr.make_event("seen", NOW, "home_3")],
                                                    "$slice": -cr.EVENTS_KEPT}}}, upsert=True)
            raise DuplicateKeyError("E11000 duplicate key")
        return await real(query, update, upsert=upsert)

    coll.update_one = racing
    await cr.record(db, "u1", "opponent_threats", "discussed", "home_2", now=NOW)
    doc = coll.docs[("u1", "opponent_threats")]
    assert [e["type"] for e in doc["events"]] == ["seen", "discussed"]


@pytest.mark.asyncio
async def test_ensure_indexes_makes_topic_unique_per_student():
    made = []

    class _C:
        async def create_index(self, keys, **kw):
            made.append((keys, kw))

    class _D(dict):
        def __getitem__(self, name):
            return _C()

    await cr.ensure_indexes(_D())
    assert ([("user_id", 1), ("topic_key", 1)], {"unique": True}) in made


def test_answer_codes_from_board_built_answers():
    assert cr.answer_kind("aim_take") == cr.answer_kind("plan") == "intention"
    assert cr.answer_kind("missed_threat") == cr.answer_kind("missed") == "not_seen"
    assert cr.answer_kind("saw") == cr.answer_kind("considered") == "seen_and_weighed"
    assert cr.answer_kind("unsure") is None
    base = dict(knows=False, practice_missed=0, game_missed=0, line_wrong=False, methods_given=[])
    assert cr.next_method(answer="aim_attack", **base) == "decision_talk"
    assert cr.next_method(answer="saw", **base) == "play_out_the_line"
    assert cr.next_method(answer="missed_threat", **base) == "explain_idea"


def test_good_decision_carries_the_lesson_as_also():
    good = [{"game_id": "g2", "ply": None, "move_san": "Nf3"}]
    live = [{"game_id": "g1", "ply": 3, "pattern": "pawn_structure"}]
    pick = cr.choose_next(now=NOW, topics=[], verdicts={}, new_games=2, moments=live, good_decisions=good)
    assert pick["pick"] == "good_decision" and pick["also"]["game_id"] == "g1"


def test_chances_carry_the_board_facts():
    games = [_game("g1", 1)]
    row = {**_threat("g1", 11, True), "fen_before": "8/8/8/8/8/8/8/K6k w - - 0 1",
           "move_san": "Kb1", "move_uci": "a1b1"}
    c = cr.chances("opponent_threats", games, [row])[0]
    assert c["fen_before"].startswith("8/8") and c["move_san"] == "Kb1" and c["move_uci"] == "a1b1"


def test_brand_new_student_two_games_is_a_lesson_not_a_concern():
    two = [{"game_id": "g1", "ply": 3, "pattern": "piece_safety"},
           {"game_id": "g2", "ply": 7, "pattern": "piece_safety"}]
    pick = cr.choose_next(now=NOW, topics=[], verdicts={}, new_games=2, moments=two, analysed_games=2)
    assert pick["pick"] == "teaching_moment"
    pick = cr.choose_next(now=NOW, topics=[], verdicts={}, new_games=2, moments=two,
                          analysed_games=cr.NEW_CONCERN_MIN_HISTORY)
    assert pick["pick"] == "new_concern"


def test_lesson_topic_is_not_looked_back_at_until_the_curriculum_says_due():
    doc = _doc("lesson:theme:fork", [cr.make_event("shown_independently", NOW, "curriculum"),
                                     cr.make_event("monitoring", NOW, "curriculum")])
    pick = cr.choose_next(now=NOW + timedelta(minutes=5), topics=[doc], verdicts={}, new_games=0)
    assert pick["pick"] == "teach_new"
    pick = cr.choose_next(now=NOW + timedelta(days=3), topics=[doc], verdicts={}, new_games=0,
                          look_back_due={"lesson:theme:fork"})
    assert pick["pick"] == "look_back" and pick["topic_key"] == "lesson:theme:fork"
