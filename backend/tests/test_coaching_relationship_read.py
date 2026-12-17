"""The read, the write and the Home 2 hooks of services/coaching_relationship.

A small in-memory stand-in for the four collections the read touches, so the
whole loop (presented, answered, advised, new games checked, follow-up chosen)
runs without a database. The moment and strength readers are stubbed: they are
other windows' code with their own tests.
"""
from datetime import datetime, timedelta, timezone

import pytest

from services import coaching_relationship as cr

T0 = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
UID = "u_test"


def _get(doc, dotted):
    cur = doc
    for part in dotted.split("."):
        if not isinstance(cur, dict):
            return None
        cur = cur.get(part)
    return cur


def _matches(doc, query):
    for k, v in query.items():
        if k == "events" and isinstance(v, dict) and "$elemMatch" in v:
            want = v["$elemMatch"]
            if not any(all(_get(e, a) == b for a, b in want.items()) for e in doc.get("events") or []):
                return False
            continue
        got = _get(doc, k)
        if isinstance(got, list) and not (isinstance(v, dict) and "$in" in v):
            if v not in got:
                return False
            continue
        if isinstance(v, dict) and "$in" in v:
            if got not in v["$in"]:
                return False
        elif got != v:
            return False
    return True


class _Cursor:
    def __init__(self, docs):
        self.docs = docs

    def sort(self, key, direction):
        floor = datetime.min.replace(tzinfo=timezone.utc)
        self.docs.sort(key=lambda d: d.get(key) or floor, reverse=direction < 0)
        return self

    def limit(self, n):
        self.docs = self.docs[:n]
        return self

    def __aiter__(self):
        async def gen():
            for d in self.docs:
                yield dict(d)
        return gen()

    async def to_list(self, length=None):
        return [dict(d) for d in self.docs[:length] if True] if length else [dict(d) for d in self.docs]


class _Coll:
    def __init__(self, docs=None):
        self.docs = list(docs or [])

    def find(self, query, projection=None):
        return _Cursor([d for d in self.docs if _matches(d, query)])

    async def find_one(self, query, projection=None):
        for d in self.docs:
            if _matches(d, query):
                return dict(d)
        return None

    async def count_documents(self, query):
        return sum(1 for d in self.docs if _matches(d, query))

    async def update_one(self, query, update, upsert=False):
        doc = next((d for d in self.docs if _matches(d, query)), None)
        if doc is None:
            if not upsert:
                return
            doc = {**{k: v for k, v in query.items() if not isinstance(v, dict)},
                   **(update.get("$setOnInsert") or {})}
            self.docs.append(doc)
        for k, v in (update.get("$set") or {}).items():
            parts = k.split(".")
            cur = doc
            for p in parts[:-1]:
                cur = cur.setdefault(p, {})
            cur[parts[-1]] = v
        for k, v in (update.get("$push") or {}).items():
            doc.setdefault(k, []).extend(v["$each"])
            doc[k] = doc[k][v["$slice"]:]
        for k, v in (update.get("$addToSet") or {}).items():
            for it in (v["$each"] if isinstance(v, dict) and "$each" in v else [v]):
                if it not in doc.setdefault(k, []):
                    doc[k].append(it)


class _DB(dict):
    def __getitem__(self, name):
        return self.setdefault(name, _Coll())

    def __getattr__(self, name):
        return self[name]


def _game(gid, played, platform="lichess", rated=True):
    return {"user_id": UID, "game_id": gid, "is_analyzed": True, "platform": platform,
            "rated": rated, "user_color": "white", "played_at_utc": played,
            "analyzed_at": played + timedelta(minutes=5)}


def _threat(gid, ply, handled):
    return {"user_id": UID, "game_id": gid, "ply": ply, "color": "white",
            "responded_to_threat": handled, "ignored_opponent_threat": not handled}


@pytest.fixture
def stubs(monkeypatch):
    state = {"moments": [], "strengths": [], "objective": None}

    async def read_moments(db, user_id, most=3, topic="", skip=(), order="topic",
                           with_coach_games=False):
        taken = {tuple(one) for one in skip}
        return [m for m in state["moments"] if (m.get("game_id"), m.get("ply")) not in taken]

    # Good decisions now come from the praise talk's reader (services/praise_talk).
    async def praise_moves(db, user_id, game_ids, objective_key=None, most=2):
        ids = {str(g) for g in game_ids}
        return [g for g in state["strengths"] if str(g.get("game_id")) in ids]

    async def active_objective(db, user_id):
        return {"topic_key": state["objective"]} if state["objective"] else None

    from services import coaching_objective, praise_talk, progress_two
    monkeypatch.setattr(progress_two, "read_moments", read_moments)
    monkeypatch.setattr(praise_talk, "praise_moves", praise_moves)
    monkeypatch.setattr(coaching_objective, "active_objective", active_objective)
    monkeypatch.setattr("services.player_coach_file.dedupe_games", lambda g: list(g))
    monkeypatch.setattr("services.standard_chess.without_variants", lambda g: list(g))
    return state


def _types(db, key="opponent_threats"):
    doc = next(d for d in db["coaching_topics"].docs if d["topic_key"] == key)
    return [e["type"] for e in doc["events"]]


TURNS = [{"id": "s1q:you"}, {"id": "s1h"}, {"id": "s1r", "kind": "say", "lines": ["x"]},
         {"id": "s1p", "choices": [{"id": "play", "href": "/play-with-coach-2?lesson=threats_check"}]}]


@pytest.mark.asyncio
async def test_home_answer_writes_what_happened_once(stubs):
    db = _DB()
    stubs["moments"] = [{"game_id": "g1", "ply": 24, "pattern": "opponent_threats"}]
    cid = "mine:g1:24:2026-12-01"
    await cr.home_presented(db, UID, {"id": cid}, now=T0)
    await cr.home_presented(db, UID, {"id": cid}, now=T0 + timedelta(minutes=1))   # a reload
    payload = {"conversation_id": cid, "turn_id": "s1q", "choice": "missed"}
    await cr.home_answered(db, UID, payload, TURNS, now=T0 + timedelta(minutes=2))
    await cr.home_answered(db, UID, payload, TURNS, now=T0 + timedelta(minutes=3))  # again
    types = _types(db)
    assert types.count("discovered") == 1 and types.count("presented") == 1
    assert types.count("discussed") == 1 and types.count("advice_given") == 1
    assert types.count("practice_assigned") == 1 and "monitoring" in types
    doc = db["coaching_topics"].docs[0]
    responded = [e for e in doc["events"] if e["type"] == "responded"][0]
    assert responded["answer"] == "missed"
    assert responded["ref"] == {"kind": "reflection", "id": f"home_2_{cid}_s1q_{UID}"}
    assert {"kind": "lesson", "id": "threats_check"} in doc["links"]
    assert "seen" not in types          # only the page can say it was on screen



@pytest.mark.asyncio
async def test_home_3_events_say_home_3_and_the_answer_keeps_its_key(stubs):
    # Answers on Home 3 go through Home 2's endpoint; the events must still
    # say the page the student was on. Anything else falls back to home_2.
    db = _DB()
    stubs["moments"] = [{"game_id": "g1", "ply": 24, "pattern": "opponent_threats"}]
    cid = "mine:g1:24"
    await cr.home_presented(db, UID, {"id": cid}, now=T0, surface="home_3")
    payload = {"conversation_id": cid, "turn_id": "s1q", "choice": "missed"}
    await cr.home_answered(db, UID, payload, TURNS, now=T0 + timedelta(minutes=1), surface="home_3")
    doc = db["coaching_topics"].docs[0]
    by_type = {e["type"]: e for e in doc["events"]}
    for kind in ("discovered", "presented", "responded", "discussed", "advice_given", "practice_assigned"):
        assert by_type[kind]["surface"] == "home_3", kind
    assert by_type["responded"]["ref"] == {"kind": "reflection", "id": f"home_2_{cid}_s1q_{UID}"}
    db2 = _DB()
    await cr.home_presented(db2, UID, {"id": cid}, now=T0, surface="anything")
    assert {e["surface"] for e in db2["coaching_topics"].docs[0]["events"]} == {"home_2"}

@pytest.mark.asyncio
async def test_typed_answer_keeps_no_code_and_no_words(stubs):
    db = _DB()
    stubs["moments"] = [{"game_id": "g1", "ply": 24, "pattern": "piece_safety"}]
    payload = {"conversation_id": "mine:g1:24:2026-12-01", "turn_id": "s1q",
               "said": "I wanted to open the f-file"}
    await cr.home_answered(db, UID, payload, TURNS, now=T0)
    doc = db["coaching_topics"].docs[0]
    responded = [e for e in doc["events"] if e["type"] == "responded"][0]
    assert "answer" not in responded
    assert "f-file" not in repr(doc)


@pytest.mark.asyncio
async def test_no_reply_no_events(stubs):
    db = _DB()
    stubs["moments"] = [{"game_id": "g1", "ply": 24, "pattern": "piece_safety"}]
    await cr.home_answered(db, UID, {"conversation_id": "mine:g1:24:x", "turn_id": "s1q"}, [], now=T0)
    assert db["coaching_topics"].docs == []


@pytest.mark.asyncio
async def test_the_whole_loop(stubs):
    """Advice on day 0; four games later, one threat answered and one missed;
    the coach opens with the answered one, then the miss, and says nothing new
    when nothing new has been played."""
    db = _DB()
    stubs["moments"] = [{"game_id": "g0", "ply": 24, "pattern": "opponent_threats"}]
    cid = "mine:g0:24:2026-12-01"
    db["games"].docs.append(_game("g0", T0 - timedelta(days=1)))
    await cr.home_presented(db, UID, {"id": cid}, now=T0)
    await cr.home_answered(db, UID, {"conversation_id": cid, "turn_id": "s1q", "choice": "missed"},
                           TURNS, now=T0)
    assert cr.on_watchlist(db["coaching_topics"].docs[0])

    # A visit right after, before any new game: nothing invented.
    first = await cr.next_conversation(db, UID, now=T0 + timedelta(minutes=10))
    assert first["pick"] in ("look_back", "teach_new") and first["moment"] is None

    # New games: a coach game (never counts), then two rated games.
    db["games"].docs += [_game("c1", T0 + timedelta(days=1), platform="coach"),
                         _game("g1", T0 + timedelta(days=2)),
                         _game("g2", T0 + timedelta(days=3))]
    db["move_observations"].docs += [_threat("c1", 10, True), _threat("g1", 14, True),
                                     _threat("g2", 22, False)]
    stubs["moments"] = []
    later = T0 + timedelta(days=4)
    out = await cr.next_conversation(db, UID, now=later)
    assert out["pick"] == "follow_up_applied"
    assert out["moment"]["game_id"] == "g1" and out["also"]["game_id"] == "g2"
    assert out["evidence"]["chances"] == 2 and out["evidence"]["handled"] == 1
    assert out["evidence"]["new_games"] == 3
    types = _types(db)
    assert {"reassessed", "applied", "repeated", "selected"} <= set(types)
    assert "improving" not in types and "resolved" not in types

    # The same visit reloaded: the games are not checked twice.
    before = len(_types(db))
    again = await cr.next_conversation(db, UID, now=later + timedelta(minutes=5))
    assert again["pick"] != "follow_up_applied" or len(_types(db)) == before
    assert _types(db).count("reassessed") == 1


@pytest.mark.asyncio
async def test_coach_games_alone_are_no_chance(stubs):
    db = _DB()
    await cr.record(db, UID, "opponent_threats", "advice_given", "home_2", now=T0)
    db["games"].docs += [_game("c1", T0 + timedelta(days=1), platform="coach"),
                         _game("c2", T0 + timedelta(days=2), platform="chessguru")]
    db["move_observations"].docs += [_threat("c1", 10, True), _threat("c2", 12, True)]
    out = await cr.next_conversation(db, UID, now=T0 + timedelta(days=3))
    assert out["pick"] != "follow_up_applied"
    types = _types(db)
    assert "applied" not in types and "improving" not in types and "resolved" not in types


@pytest.mark.asyncio
async def test_page_cannot_write_server_events(monkeypatch):
    from fastapi import HTTPException

    from routes import coach_relationship as route

    db = _DB()
    route.set_db(db)

    class _U:
        user_id = UID

    for bad in ("applied", "resolved", "presented", "practice_completed"):
        with pytest.raises(HTTPException):
            await route.post_topic_event({"topic_key": "opponent_threats", "type": bad}, _U())
    with pytest.raises(HTTPException):
        await route.post_topic_event({"topic_key": {"$ne": 1}, "type": "seen"}, _U())
    ok = await route.post_topic_event({"topic_key": "lesson:theme:fork", "type": "shown_independently",
                                       "surface": "curriculum",
                                       "ref": {"kind": "solve_attempt", "id": "abc123"},
                                       "concepts": ["CG-08-01"]}, _U())
    assert ok == {"recorded": True}
    dup = await route.post_topic_event({"topic_key": "lesson:theme:fork", "type": "shown_independently",
                                        "surface": "curriculum",
                                        "ref": {"kind": "solve_attempt", "id": "abc123"}}, _U())
    assert dup == {"recorded": False}
    doc = db["coaching_topics"].docs[0]
    assert doc["concepts"] == ["CG-08-01"] and cr.on_watchlist(doc)


@pytest.mark.asyncio
async def test_practice_game_started_and_really_finished(stubs):
    db = _DB()
    stubs["moments"] = [{"game_id": "g1", "ply": 24, "pattern": "opponent_threats"}]
    cid = "mine:g1:24:2026-12-01"
    await cr.home_answered(db, UID, {"conversation_id": cid, "turn_id": "s1q", "choice": "missed"},
                           TURNS, now=T0)
    # A game with some other lesson, or none, is not practice for this topic.
    await cr.pwc_started(db, UID, None, "s0")
    await cr.pwc_started(db, UID, "some_other_lesson", "s0")
    assert "practice_started" not in _types(db)

    for sid, status, plies in (("s_ab", "abandoned", 40), ("s_rs", "resigned", 4),
                               ("s_ok", "completed", 30)):
        await cr.pwc_started(db, UID, "threats_check", sid)
        db["coach_sessions"].docs.append({"session_id": sid, "user_id": UID, "status": status,
                                          "result": "loss", "move_history": [{}] * plies})
    await cr.pwc_started(db, UID, "threats_check", "s_ok")      # a reload of /start
    assert _types(db).count("practice_started") == 3

    stubs["moments"] = []
    await cr.next_conversation(db, UID, now=T0 + timedelta(hours=1))
    await cr.next_conversation(db, UID, now=T0 + timedelta(hours=2))
    doc = db["coaching_topics"].docs[0]
    done = [e["ref"]["id"] for e in doc["events"] if e["type"] == "practice_completed"]
    assert done == ["s_ok"]


def test_really_finished():
    assert cr.game_really_finished({"status": "completed", "result": "draw"})
    assert not cr.game_really_finished({"status": "completed"})
    assert not cr.game_really_finished({"status": "abandoned", "result": "loss", "move_history": [{}] * 80})
    assert not cr.game_really_finished({"status": "active"})
    assert cr.game_really_finished({"status": "resigned", "move_history": [{}] * cr.PRACTICE_MIN_PLIES_IF_RESIGNED})


@pytest.mark.asyncio
async def test_an_answered_talk_survives_a_reload(stubs):
    """Tester, 14 Dec: after a reload the talk must carry on, not vanish."""
    db = _DB()
    db["games"].docs.append(_game("g1", T0 - timedelta(days=1)))
    stubs["moments"] = [{"game_id": "g1", "ply": 24, "pattern": "piece_safety"}]
    first = await cr.next_conversation(db, UID, now=T0)
    assert first["pick"] == "teaching_moment" and first["moment"]["ply"] == 24
    cid = "mine:g1:24"
    await cr.home_presented(db, UID, {"id": cid}, now=T0)
    await cr.home_answered(db, UID, {"conversation_id": cid, "turn_id": "s1q", "choice": "aim_take"},
                           TURNS, now=T0 + timedelta(minutes=1))
    again = await cr.next_conversation(db, UID, now=T0 + timedelta(minutes=5))
    assert again["same_visit"] and again["pick"] == "teaching_moment"
    # The same move as the first load, words and all (playwithcoach, 16 Dec:
    # a reload used to return a bare {game_id, ply}).
    assert again["moment"] == first["moment"] and again["moment"]["pattern"] == "piece_safety"
    responded = [e for e in db["coaching_topics"].docs[0]["events"] if e["type"] == "responded"][0]
    assert responded["answer"] == "aim_take"
    # The next day, with no new game, the discussed move is not asked again.
    later = await cr.next_conversation(db, UID, now=T0 + timedelta(days=1))
    assert not later["same_visit"]
    assert (later["moment"] or {}).get("ply") != 24 or later["pick"] == "unfinished"


@pytest.mark.asyncio
async def test_view_as_writes_nothing(stubs):
    db = _DB()
    await cr.record(db, UID, "opponent_threats", "advice_given", "home_2", now=T0)
    db["games"].docs += [_game("g1", T0 + timedelta(days=1)), _game("g2", T0 + timedelta(days=2))]
    db["move_observations"].docs += [_threat("g1", 10, True), _threat("g2", 12, False)]
    db["coach_sessions"].docs.append({"session_id": "s1", "user_id": UID, "status": "completed", "result": "win"})
    before = repr(db["coaching_topics"].docs)
    out = await cr.next_conversation(db, UID, now=T0 + timedelta(days=3), write=False)
    assert out["pick"] == "follow_up_applied"          # the answer is the same ...
    assert repr(db["coaching_topics"].docs) == before   # ... and nothing was written


@pytest.mark.asyncio
async def test_lesson_look_back_only_when_the_day_card_says_due(stubs):
    """Curriculum window, 14 Dec: day 3 and day 10 after "alone", read from the
    day card's stored set; never a second schedule here."""
    db = _DB()
    alone = T0
    await cr.record(db, UID, "lesson:theme:fork", "shown_independently", "curriculum", now=alone,
                    ref={"kind": "solve_attempt", "id": "p1"})
    # Minutes later, nothing stored as due: no look back.
    soon = await cr.next_conversation(db, UID, now=alone + timedelta(minutes=5), tz_name="Asia/Kolkata")
    assert soon["pick"] == "teach_new"
    # Day 3: the day card's doc lists it.
    day3 = alone + timedelta(days=3)
    from services import daily_plan as dp
    today = dp.local_day(day3, dp.zone("Asia/Kolkata")).isoformat()
    db["daily_plans"].docs.append({"user_id": UID, "day": today, "look_backs_due": ["lesson:theme:fork"]})
    due = await cr.next_conversation(db, UID, now=day3, tz_name="Asia/Kolkata")
    assert due["pick"] == "look_back" and due["topic"]["key"] == "lesson:theme:fork"
    # Done today on the day card: the stored set still lists it, the memory does not.
    await cr.record(db, UID, "lesson:theme:fork", "recalled", "curriculum", now=day3 + timedelta(minutes=30),
                    ref={"kind": "solve_attempt", "id": "p2"})
    topics = await cr.read_topics(db, UID)
    same_day = day3 + timedelta(hours=1)
    assert dp.local_day(same_day, dp.zone("Asia/Kolkata")).isoformat() == today
    assert await cr.lesson_look_backs_due(db, UID, same_day, "Asia/Kolkata", topics) == set()
    # A day with no day card made yet: nothing due, and nothing heavy read.
    assert await cr.lesson_look_backs_due(db, UID, day3 + timedelta(days=2), "Asia/Kolkata", topics) == set()


@pytest.mark.asyncio
async def test_a_game_topic_look_back_needs_no_day_card(stubs):
    db = _DB()
    await cr.record(db, UID, "opponent_threats", "advice_given", "home_2", now=T0)
    out = await cr.next_conversation(db, UID, now=T0 + timedelta(days=1))
    assert out["pick"] == "look_back" and out["topic"]["key"] == "opponent_threats"


@pytest.mark.asyncio
async def test_the_read_route_writes_nothing_in_view_as(stubs):
    from types import SimpleNamespace

    from routes import coach_relationship as route

    db = _DB()
    route.set_db(db)
    db["games"].docs.append(_game("g1", T0 - timedelta(days=1)))
    stubs["moments"] = [{"game_id": "g1", "ply": 24, "pattern": "piece_safety"}]

    class _U:
        user_id = UID

    looked = SimpleNamespace(state=SimpleNamespace(view_as={"target_user_id": UID}))
    out = await route.get_next_conversation(looked, "", _U())
    assert out["pick"] == "teaching_moment" and db["coaching_topics"].docs == []
    own = SimpleNamespace(state=SimpleNamespace())
    await route.get_next_conversation(own, "", _U())
    assert db["coaching_topics"].docs                 # the student's own visit is remembered


@pytest.mark.asyncio
async def test_a_good_decision_is_selected_as_the_good_move_itself(stubs):
    # The praise talk is about the good move, so coach memory points there:
    # the selection's ref is that move, and a reload finds the same move.
    db = _DB()
    db["games"].docs.append(_game("g1", T0 + timedelta(days=1)))
    stubs["strengths"] = [{"game_id": "g1", "ply": 17, "move_number": 9, "move_san": "Bxd8",
                           "kind": "punished_opponent_blunder", "topic_key": "missed_tactic",
                           "praise": True}]
    out = await cr.next_conversation(db, UID, now=T0 + timedelta(days=3))
    assert out["pick"] == "good_decision" and out["topic"]["key"] == "missed_tactic"
    assert (out["moment"]["game_id"], out["moment"]["ply"]) == ("g1", 17)
    doc = next(d for d in db["coaching_topics"].docs if d["topic_key"] == "missed_tactic")
    selected = [e for e in doc["events"] if e["type"] == "selected"][-1]
    assert selected["ref"]["id"] == "g1:17"
    assert await cr.topic_for_move(db, UID, "g1", 17) == "missed_tactic"
    again = await cr.next_conversation(db, UID, now=T0 + timedelta(days=3, minutes=5))
    assert again["pick"] == "good_decision"
    assert (again["moment"]["game_id"], str(again["moment"]["ply"])) == ("g1", "17")


def _threat_move(gid, ply, handled, number):
    return {**_threat(gid, ply, handled), "move_number": number,
            "fen_before": "4k3/8/8/8/8/8/8/4K3 w - - 0 1", "move_san": "Kd2", "move_uci": "e1d2"}


@pytest.mark.asyncio
async def test_a_follow_up_reload_keeps_its_board(stubs):
    """A follow-up reloaded in the same visit returns the same chance, with its
    board and move, not a bare pointer."""
    db = _DB()
    await cr.record(db, UID, "opponent_threats", "advice_given", "home_2", now=T0)
    db["games"].docs += [_game("g1", T0 + timedelta(days=1))]
    db["move_observations"].docs += [_threat_move("g1", 14, True, 7)]
    later = T0 + timedelta(days=2)
    first = await cr.next_conversation(db, UID, now=later)
    assert first["pick"] == "follow_up_applied" and first["also"] is None
    assert first["moment"]["fen_before"] and first["moment"]["move_number"] == 7
    again = await cr.next_conversation(db, UID, now=later + timedelta(minutes=5))
    assert again["same_visit"] and again["pick"] == "follow_up_applied"
    # A good follow-up with no miss stays in `moment`, as on the first load.
    assert again["moment"] == first["moment"] and again["also"] is None


@pytest.mark.asyncio
async def test_a_repeated_follow_up_reload_keeps_its_board(stubs):
    db = _DB()
    await cr.record(db, UID, "opponent_threats", "advice_given", "home_2", now=T0)
    db["games"].docs += [_game("g1", T0 + timedelta(days=1))]
    db["move_observations"].docs += [_threat_move("g1", 20, False, 10)]
    later = T0 + timedelta(days=2)
    first = await cr.next_conversation(db, UID, now=later)
    assert first["pick"] == "follow_up_repeated"
    again = await cr.next_conversation(db, UID, now=later + timedelta(minutes=5))
    assert again["same_visit"] and again["moment"] == first["moment"]
    assert again["moment"]["outcome"] == "missed" and again["moment"]["move_san"] == "Kd2"


# ------------------------------------------------------------ S11 journey D4/D5

def _advised(db, key="opponent_threats", at=None):
    return cr.record(db, UID, key, "advice_given", "home_2", now=at or T0)


@pytest.mark.asyncio
async def test_d4_good_news_then_a_new_miss_under_its_own_topic(stubs):
    """D4: every threat answered, so the follow-up has no miss of its own. The
    good news is said, then a real miss from the new games; that move is
    selected under its own topic too, the answer goes there, a reload keeps
    the follow-up."""
    db = _DB()
    await _advised(db)
    db["games"].docs += [_game("g1", T0 + timedelta(days=1)), _game("g2", T0 + timedelta(days=2))]
    db["move_observations"].docs += [_threat("g1", 14, True), _threat("g2", 22, True)]
    stubs["moments"] = [{"game_id": "g2", "ply": 31, "pattern": "piece_safety"}]
    visit = T0 + timedelta(days=3)
    out = await cr.next_conversation(db, UID, now=visit)
    assert out["pick"] == "follow_up_applied" and out["topic"]["key"] == "opponent_threats"
    assert out["also"]["game_id"] == "g2" and out["also"]["ply"] == 31
    assert "selected" in _types(db, "piece_safety")
    own = [e for e in next(d for d in db["coaching_topics"].docs if d["topic_key"] == "piece_safety")["events"]
           if e["type"] == "selected"]
    assert own[0]["ref"] == cr.move_ref("g2", 31) and own[0]["pick"] == "teaching_moment"
    assert await cr.topic_for_move(db, UID, "g2", 31) == "piece_safety"
    # The visit's own selection stays the newest: a reload shows the same talk
    # and writes nothing more.
    key, sel = cr.last_selection(db["coaching_topics"].docs)
    assert key == "opponent_threats" and sel["pick"] == "follow_up_applied"
    before = sum(len(d["events"]) for d in db["coaching_topics"].docs)
    again = await cr.next_conversation(db, UID, now=visit + timedelta(minutes=5))
    assert again["pick"] == "follow_up_applied" and again["also"] == out["also"]   # words and all
    assert sum(len(d["events"]) for d in db["coaching_topics"].docs) == before


@pytest.mark.asyncio
async def test_d4_own_miss_stays_under_the_watched_topic(stubs):
    db = _DB()
    await _advised(db)
    db["games"].docs += [_game("g1", T0 + timedelta(days=1)), _game("g2", T0 + timedelta(days=2))]
    db["move_observations"].docs += [_threat("g1", 14, True), _threat("g2", 22, False)]
    stubs["moments"] = [{"game_id": "g2", "ply": 31, "pattern": "piece_safety"}]
    out = await cr.next_conversation(db, UID, now=T0 + timedelta(days=3))
    assert out["pick"] == "follow_up_applied" and out["also"]["ply"] == 22
    assert not any(d["topic_key"] == "piece_safety" for d in db["coaching_topics"].docs)
    assert await cr.topic_for_move(db, UID, "g2", 22) == "opponent_threats"


@pytest.mark.asyncio
async def test_d5_no_new_games_still_offers_the_misses_never_spoken_about(stubs):
    """D5: a D4 visit picked one miss and the student did not talk; the next
    day, with no new game, the other D4 miss is offered, not a generic
    look-back. A miss already selected is not offered again; after seven
    days nothing is carried."""
    db = _DB()
    db["games"].docs += [_game("g1", T0 - timedelta(days=1)), _game("g2", T0 - timedelta(hours=20))]
    stubs["moments"] = [{"game_id": "g2", "ply": 31, "pattern": "piece_safety"},
                        {"game_id": "g1", "ply": 17, "pattern": "pawn_structure"}]
    d4 = await cr.next_conversation(db, UID, now=T0)
    assert d4["pick"] == "teaching_moment" and d4["moment"]["game_id"] == "g2"
    d5 = await cr.next_conversation(db, UID, now=T0 + timedelta(days=1))
    assert d5["evidence"]["new_games"] == 0
    assert d5["pick"] == "teaching_moment" and d5["moment"]["game_id"] == "g1"
    # Both now selected: nothing left to carry, so the plan's look-back.
    d6 = await cr.next_conversation(db, UID, now=T0 + timedelta(days=2))
    assert d6["pick"] in ("look_back", "teach_new") and d6["moment"] is None
    # A fresh student whose misses are eight days old: nothing carried.
    db2 = _DB()
    db2["games"].docs += [_game("g9", T0 - timedelta(days=8))]
    stubs["moments"] = [{"game_id": "g9", "ply": 11, "pattern": "piece_safety"}]
    await cr.record(db2, UID, "piece_safety", "selected", "home", now=T0 - timedelta(days=7, hours=23),
                    ref=cr.move_ref("g0", 5), pick="teaching_moment")
    old = await cr.next_conversation(db2, UID, now=T0)
    assert old["pick"] != "teaching_moment" or old["moment"]["game_id"] != "g9"


@pytest.mark.asyncio
async def test_d5_an_unfinished_talk_comes_before_a_carried_miss(stubs):
    db = _DB()
    db["games"].docs += [_game("g1", T0 - timedelta(days=1)), _game("g2", T0 - timedelta(hours=20))]
    stubs["moments"] = [{"game_id": "g2", "ply": 31, "pattern": "piece_safety"},
                        {"game_id": "g1", "ply": 17, "pattern": "pawn_structure"}]
    await cr.next_conversation(db, UID, now=T0)
    await cr.home_presented(db, UID, {"id": "mine:g2:31"}, now=T0 + timedelta(minutes=1))
    d5 = await cr.next_conversation(db, UID, now=T0 + timedelta(days=1))
    assert d5["pick"] == "unfinished" and d5["moment"]["game_id"] == "g2"
