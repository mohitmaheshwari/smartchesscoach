"""Home's coach: what it recommends, and what it does with the answer."""
import asyncio
import json
import os
import sys
from datetime import datetime, timedelta, timezone

import chess
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from test_academy_routes import _Coll, _Cursor, _DB, _get, _matches  # noqa: E402

from routes import academy  # noqa: E402
from services import academy_service as svc  # noqa: E402
from services import first_steps as fs  # noqa: E402
from services import home_activity as ha  # noqa: E402
from services import home_coach as hc  # noqa: E402
from services import home_lesson as hl  # noqa: E402
from services import home_moment as hm  # noqa: E402
from services import home_options as hop  # noqa: E402

NOW = datetime.now(timezone.utc)
FEN = "r1bqkbnr/ppp2ppp/2np4/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 0 4"   # Ng5 runs into the queen


def run(coro):
    return asyncio.run(coro)


def _ok(row, query):
    plain = {}
    for k, v in (query or {}).items():
        if isinstance(v, dict) and "$type" in v:
            if not isinstance(_get(row, k), str):
                return False
        elif isinstance(v, dict) and "$exists" in v:
            if (_get(row, k) is not None) != v["$exists"]:
                return False
        else:
            plain[k] = v
    return _matches(row, plain)


class _C(_Coll):
    def find(self, query=None, projection=None):
        return _Cursor([r for r in self.rows if _ok(r, query)])

    async def find_one(self, query=None, projection=None, sort=None):
        return next((dict(r) for r in self.rows if _ok(r, query)), None)

    async def count_documents(self, query, limit=None):
        return len([r for r in self.rows if _ok(r, query)])


class DB(_DB):
    def __getitem__(self, name):
        return self._c.setdefault(name, _C())


@pytest.fixture
def db(monkeypatch):
    database = DB()
    monkeypatch.setattr(academy, "db", database)
    monkeypatch.setattr(hc, "_start", lambda *a: False)
    hc._running.clear()
    hc._tried.clear()
    return database


def student(db, uid="asha", **extra):
    db.users.rows.append({"user_id": uid, "name": "Asha Rao", **extra})
    return uid


def with_game(db, uid="asha", days=1, **extra):
    db.games.rows.append({"user_id": uid, "game_id": "g1", "result": "0-1", "user_color": "white", "is_analyzed": True,
                          "platform": "lichess", "played_at_utc": NOW - timedelta(days=days),
                          "imported_at": NOW.isoformat(), **extra})


def with_mistake(db, uid="asha", game="g1", n=4):
    db.move_observations.rows.append({
        "user_id": uid, "game_id": game, "move_number": n, "fen_before": FEN, "move_san": "Ng5", "move_uci": "f3g5",
        "color": "white", "cp_loss": 300, "derived_at": NOW,
        "destination_safety_exact": {"fires": True, "net_material_loss_cp": 320, "moved_piece": "knight",
                                     "destination": "g5", "opponent_reply_san": "Qxg5"}})


def home(db, uid="asha", **kw):
    return run(hc.for_page(db, uid, **kw))


def answer(db, step, uid="asha", pid="game_g1_m4", **kw):
    return run(hc.answer_position(db, uid, {"position_id": pid, "step": step, **kw}))


# ---------------------------------------------------------------------------
# a beginner
# ---------------------------------------------------------------------------
def test_beginner_gets_a_lesson_on_home(db):
    student(db)
    got = home(db)
    assert got["stage"] == "beginner"
    assert got["do_next"]["kind"] == "lesson" and got["do_next"]["where"] == "here"
    assert got["teach"]["session"]["session_id"] is None
    assert got["teach"]["session"]["current"]["kind"] == "tap_reach"
    assert db[fs.SESSIONS].rows == []                  # looking writes no lesson
    assert "correct" not in json.dumps(got["teach"])


def test_someone_learning_the_moves_is_not_quizzed(db):
    student(db, self_assessed_level="learning_moves")
    got = home(db)
    assert got["teach"]["session"]["class_id"] == "rook"


def test_someone_who_plays_is_not_sent_to_the_rook(db):
    student(db, self_assessed_level="plays_regularly")
    got = home(db)
    assert got["stage"] == "no_games" and got["teach"] is None
    assert got["do_next"]["href"] in ("/import", "/play-with-coach")


def test_a_lesson_can_be_started_answered_and_left(db):
    student(db, self_assessed_level="learning_moves")
    me = {"user_id": "asha", "self_assessed_level": "learning_moves"}
    view = run(hl.start(db, me))
    assert view["session_id"] and run(hl.start(db, me))["session_id"] == view["session_id"]
    item = view["current"]
    run(hl.answer(db, me, {"session_id": view["session_id"], "item_id": item["id"],
                           "answer": {"watched": True} if item["kind"] == "show" else {"square": "a8"}}))
    got = home(db)
    assert got["do_next"]["kind"] == "lesson" and got["teach"]["session"]["session_id"] == view["session_id"]


def test_nobody_reads_or_writes_somebody_elses_lessons(db):
    student(db)
    student(db, "ben")
    db[svc.STUDENTS].rows.append({"student_id": "st_ben", "child_user_id": "ben", "academy_id": "ac", "deleted_at": None,
                                  "display_name": "Ben", "consent": {"status": "given"}, "first_steps": {"level": 2}})
    ben = run(hl.start(db, {"user_id": "ben"}))
    assert db[fs.SESSIONS].rows[0]["student_id"] == "st_ben"
    asha = {"user_id": "asha"}
    for act in (hl.answer, hl.next_item, hl.retry):
        with pytest.raises(Exception) as exc:
            run(act(db, asha, {"session_id": ben["session_id"], "item_id": ben["current"]["id"], "answer": {}}))
        assert exc.value.status_code == 409
    assert run(hl.lesson_state(db, asha))["view"]["kind"] == "placement"        # not Ben's level
    run(hl.start(db, asha))
    assert [r["user_id"] for r in db[fs.SESSIONS].rows] == ["ben", "asha"]
    # Finishing her level check changes nothing of Ben's.
    assert db[svc.STUDENTS].rows == [db[svc.STUDENTS].rows[0]] and db[svc.STUDENTS].rows[0]["first_steps"] == {"level": 2}


def test_a_parent_who_has_not_agreed_links_nothing(db):
    student(db)
    db[svc.STUDENTS].rows.append({"student_id": "st", "child_user_id": "asha", "deleted_at": None,
                                  "consent": {"status": "pending"}})
    assert run(hl.student_for(db, {"user_id": "asha"}))["student_id"] == "me_asha"


def test_the_end_of_a_lesson_speaks_to_the_student():
    say = hl._summary({"kind": "class", "class_id": "rook", "summary": {"passed": True, "say": "You now knows"}})["say"]
    assert say == "You now know how the rook moves. Next time I'll check it has stuck."


# ---------------------------------------------------------------------------
# a position from their own game
# ---------------------------------------------------------------------------
def test_regular_student_gets_one_position(db):
    student(db)
    with_game(db, days=9)
    with_mistake(db)
    got = home(db)
    assert got["stage"] == "ready" and got["do_next"]["id"] == "position:game_g1_m4"
    t = got["teach"]
    assert t["step"]["fen"] == FEN and t["orientation"] == "white"
    assert t["say"] == "You had White here, and you put your knight on g5. They could take it there."
    text = json.dumps(got)
    assert "target_moves" not in text and "Qxg5" not in text and "cp" not in text.replace("cp_", "cp")
    assert home(db)["teach"]["position_id"] == t["position_id"]               # it stays put


def test_a_safe_move_is_right_and_recorded_where_progress_reads(db):
    student(db); with_game(db); with_mistake(db); home(db)
    out = answer(db, "move", move="d1e2")
    assert out["verdict"] == "right" and out["finished"] and out["say"] == "Yes. Your queen is safe on e2."
    row = db.training_solve_attempts.rows[0]
    assert (row["verdict"], row["assistance"], row["solved"], row["user_id"]) == ("met", "none", True, "asha")
    after = home(db)
    assert after["greeting"] == "You found that one on your own, Asha."
    assert after["do_next"]["kind"] == "play" or "on your own" in after["do_next"]["why"]


def test_a_hint_is_help(db):
    student(db); with_game(db); with_mistake(db); home(db)
    assert run(hc.position_hint(db, "asha", "game_g1_m4"))
    answer(db, "move", move="d1e2")
    assert db.training_solve_attempts.rows[0]["assistance"] == "hint_shown"
    assert home(db)["greeting"] == "You found that one with a hint, Asha."


def test_wrong_move_then_reply_then_reason(db):
    student(db); with_game(db); with_mistake(db); home(db)
    out = answer(db, "move", move="f3g5")
    assert out["verdict"] == "not_yet" and out["next"]["step"] == "reply" and out["next"]["side_to_move"] == "black"
    assert "punish" not in json.dumps(out)
    out = answer(db, "reply", move="d8g5")
    assert out["verdict"] == "right" and out["say"] == "Yes: their queen takes your knight on g5, and you can't take back."
    assert out["next"]["input"] == "choice"
    out = answer(db, "thought", choice="miscounted")
    assert out["finished"] and out["verdict"] == "thanks"
    row = db.training_solve_attempts.rows[0]
    assert (row["reply_found"], row["cause"], row["cause_from"], row["verdict"]) == (True, "miscounted", "student", "not_met")
    assert home(db)["do_next"]["href"] == "/calculation-test"                 # taught by the reason


def test_not_finding_the_reply_means_not_seen(db):
    student(db); with_game(db); with_mistake(db); home(db)
    answer(db, "move", move="f3g5")
    out = answer(db, "reply", move="a7a6")
    assert out["verdict"] == "shown" and out["arrows"] == [["d8", "g5", "red"]] and out["finished"]
    row = db.training_solve_attempts.rows[0]
    assert (row["cause"], row["cause_from"]) == ("not_seen", "board")
    # Trying again after being shown is help, not alone.
    answer(db, "move", move="d1e2")
    assert db.training_solve_attempts.rows[1]["assistance"] == "hint_shown"


def test_unsure_records_no_reason(db):
    student(db); with_game(db); with_mistake(db); home(db)
    answer(db, "move", move="f3g5"); answer(db, "reply", move="d8g5"); answer(db, "thought", choice="unsure")
    assert db.training_solve_attempts.rows[0]["cause"] == "unknown"


def test_a_move_that_cannot_be_judged_is_not_marked(db):
    student(db); with_game(db); with_mistake(db); home(db)
    out = answer(db, "move", move="a2a3")
    assert out["verdict"] == "cannot_tell" and out["next"]["step"] == "move"
    assert db.training_solve_attempts.rows == []


def test_answers_out_of_turn_or_for_another_position_are_refused(db):
    student(db); with_game(db); with_mistake(db); home(db)
    for kw in ({"step": "reply", "move": "d8g5"}, {"step": "thought", "choice": "not_seen"}, {"step": "nonsense"}):
        with pytest.raises(hm.CannotAnswer):
            answer(db, **kw)
    with pytest.raises(hm.CannotAnswer):
        answer(db, "move", pid="game_other_m9", move="d1e2")
    student(db, "ben")
    with pytest.raises(hm.CannotAnswer):
        answer(db, "move", uid="ben", move="d1e2")


def test_an_admin_looking_writes_nothing(db):
    student(db); with_game(db, days=9); with_mistake(db)
    got = home(db, may_write=False)
    assert got["teach"] and db.users.rows[0].get("home_coach") is None


# a threat, and something to win
MATE_THREAT = "r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR b KQkq - 4 4"       # Qxf7 mate is coming


def _moment(topic, fen, **kw):
    return {"user_id": "asha", "tries": 0, "hint": False, "situation": {
        "topic_key": topic, "position_id": "game_g_m4", "fen": fen, "target_moves": [], "accepted_moves": [],
        "ranking": [], "source": {}, **kw}}


def test_a_threat_left_standing():
    m = _moment(hm.THREATS, MATE_THREAT)
    out, row, _ = hm.play(m, "move", move="a7a6")
    assert out["next"]["step"] == "reply" and out["next"]["side_to_move"] == "white" and row["verdict"] == "not_met"
    out, _, facts = hm.play(m, "reply", move="h5f7")
    assert out["say"] == "Yes: their queen goes to f7, and that's checkmate." and facts == {"reply_found": True}


def test_something_to_win_gets_a_second_look_before_it_is_shown():
    m = _moment(hm.TACTIC, "4k3/8/8/3q4/8/2N5/8/4K3 w - - 0 1", target_moves=["c3d5"])
    out, _, _ = hm.play(m, "move", move="e1e2")
    assert out["verdict"] == "not_yet" and "d5" not in json.dumps(out["say"]) and out["next"]["step"] == "move"
    out, row, _ = hm.play(m, "move", move="e1f1")
    assert out["verdict"] == "shown" and "Nxd5" in out["say"] and out["arrows"] == [["c3", "d5", "green"]]
    assert row["assistance"] == "hint_shown"
    hm.play(m, "thought", choice="not_seen")
    out, row, _ = hm.play(m, "move", move="c3d5")
    assert out["verdict"] == "right" and row["assistance"] == "hint_shown"


def test_a_reason_still_stands_after_a_second_try(db):
    student(db); with_game(db); with_mistake(db); home(db)
    answer(db, "move", move="f3g5"); answer(db, "reply", move="d8g5"); answer(db, "thought", choice="miscounted")
    answer(db, "move", move="d1e2")                   # got it the second time, with help
    assert home(db)["do_next"]["href"] == "/calculation-test"


def test_mate_is_said_in_words():
    out, _, _ = hm.play(_moment(hm.TACTIC, "6k1/5ppp/8/8/8/8/5PPP/3R2K1 w - - 0 1", target_moves=["d1d8"]), "move", move="d1d8")
    assert out["say"] == "Yes! Rd8, checkmate."


# ---------------------------------------------------------------------------
# the recommendation
# ---------------------------------------------------------------------------
def test_opened_then_left_is_said_and_then_dropped(db):
    student(db); with_game(db, days=9); with_mistake(db)
    first = home(db)["do_next"]["id"]
    run(hc.opened(db, "asha", first))
    db.users.rows[0]["home_coach"]["opened"]["at"] = (NOW - timedelta(minutes=10)).isoformat()
    got = home(db)
    assert got["do_next"]["id"] == first and got["do_next"]["same_as_before"]
    assert got["do_next"]["why"].startswith("You opened this one earlier.")
    run(hc.opened(db, "asha", first))
    assert home(db)["do_next"]["id"] != first


def test_pressing_something_that_was_not_recommended_is_ignored(db):
    student(db); with_game(db); home(db)
    run(hc.opened(db, "asha", "position:made_up"))
    assert not db.users.rows[0]["home_coach"].get("opened")


def test_the_focus_is_the_one_progress_shows(db, monkeypatch):
    student(db); with_game(db); with_mistake(db)
    from services import coaching_objective as co

    async def one(_db, _uid):
        return {"topic_key": "piece_safety", "title": "Keeping your pieces safe", "what_to_do": "Look first.",
                "since": "2026-12-01T00:00:00+00:00", "chosen_from": "focus"}
    monkeypatch.setattr(co, "active_objective", one)
    assert home(db)["focus"] == {"title": "Keeping your pieces safe", "what_to_do": "Look first.", "why": None,
                                 "since": "1 December", "href": home(db)["focus"]["href"]}


def test_news_is_only_what_is_new(db):
    student(db); with_game(db, days=3)
    assert home(db)["news"] == []
    db.users.rows[0]["home_coach"]["seen_at"] = (NOW - timedelta(days=2)).isoformat()
    assert home(db)["news"] == []
    db.games.rows.append({**db.games.rows[0], "game_id": "g2", "result": "1-0", "played_at_utc": NOW - timedelta(hours=1)})
    db.users.rows[0]["home_coach"]["seen_at"] = (NOW - timedelta(days=2)).isoformat()
    assert home(db)["news"] == [{"text": "You won a game, with White.", "href": "/game/g2"}]
    assert home(db)["news"]                           # still news a moment later, on the same visit


def test_enough_for_now(db):
    student(db); with_game(db, days=9)
    now = NOW
    done = [{"kind": "position", "key": str(i), "at": now - timedelta(minutes=i + 1), "outcome": "alone", "text": "", "href": None}
            for i in range(5)]
    assert hop.rank([hop.play_option("ready")], done, now=now)[0]["kind"] == "rest"


def test_a_broken_store_still_opens_home(db, monkeypatch):
    student(db); with_game(db)

    async def broken(*a, **k):
        raise RuntimeError("down")
    monkeypatch.setattr(ha, "recent", broken)
    monkeypatch.setattr(hc, "_moment", broken)
    monkeypatch.setattr(hc, "_noticed", broken)
    got = home(db)
    assert got["do_next"]["title"] and got["more"]


def test_every_recommendation_reads_whole(db):
    for o in (hop.play_option("no_games"), hop.play_option("ready"), hop.CONNECT, hop.WATCH, hop.COUNT, hop.REST):
        assert o["why"].endswith((".", "?")) and o["title"] and (o["href"] or o["where"] == "here")


# ---------------------------------------------------------------------------
# the outcomes stay apart
# ---------------------------------------------------------------------------
def test_puzzles_solved_after_seeing_the_answer_are_help(db):
    db.puzzle_attempts.rows.append({"user_id": "asha", "puzzle_id": "p1", "at": NOW, "correct": True})
    assert run(ha._puzzles(db, "asha"))[0]["outcome"] == "not_scored"          # nobody recorded whether help was used
    db.puzzle_reveals.rows.append({"user_id": "asha", "puzzle_id": "p1", "created_at": NOW.isoformat()})
    assert run(ha._puzzles(db, "asha"))[0]["outcome"] == "with_help"


def test_opening_a_game_is_not_going_through_it(db):
    db.reflection_sessions.rows.append({"user_id": "asha", "reflection_kind": "coaching_conversation", "game_id": "g1",
                                        "created_at": NOW, "coaching": {"coach_said": "What did you see?", "student_said": ""}})
    assert run(ha._talks(db, "asha"))[0]["outcome"] == "opened"


def test_activity_the_app_knows_and_the_last_one_counts(db):
    db.training_solve_attempts.rows += [
        {"user_id": "asha", "schema_version": "objective_practice.v1", "position_id": "x", "verdict": v, "assistance": "none",
         "objective_key": "piece_safety", "attempted_at": (NOW - timedelta(minutes=m)).isoformat()}
        for v, m in (("not_met", 9), ("met", 5))]
    got = run(ha.recent(db, "asha"))
    assert [(e["kind"], e["outcome"]) for e in got] == [("position", "alone")]


# ---------------------------------------------------------------------------
# the AI
# ---------------------------------------------------------------------------
OPTIONS = [{"id": "position:x"}, {"id": "play:new"}]


@pytest.mark.parametrize("why", [
    "Play Nf3 and you win.", "You always lose pieces.", "You rushed because you were nervous.", "Your knight was hanging.",
    "You are 40% better.", "Great work!", "", "word " * 60, "This is a habit of yours.", "You mastered this."])
def test_words_that_may_not_be_printed(why):
    assert hc.check({"id": "play:new", "why": why, "greeting": "Hello."}, OPTIONS) is None


def test_the_ai_can_only_pick_from_the_list():
    assert hc.check({"id": "opening:made_up", "why": "Let's look at this together."}, OPTIONS) is None
    got = hc.check({"id": "play:new", "why": "You worked on it alone, so let's try it for real.", "greeting": "You are a blunder."}, OPTIONS)
    assert got == {"id": "play:new", "why": "You worked on it alone, so let's try it for real.", "greeting": ""}


def test_the_ais_pick_stands_until_something_happens(db, monkeypatch):
    student(db); with_game(db, days=9); with_mistake(db)
    started = []
    monkeypatch.setattr(hc, "_start", lambda _db, uid, key, brief: started.append((key, brief)) or True)
    assert home(db)["updating"] is True
    key, brief = started[-1]

    async def llm(system, user, **kw):
        return '{"id": "watch", "why": "Let\'s start somewhere quiet today.", "greeting": "Nice to see you."}'
    assert run(hc.think(db, "asha", key, brief, llm))
    got = home(db)
    assert (got["do_next"]["kind"], got["decided_by"], got["updating"]) == ("watch", "coach", False)
    assert got["greeting"] == "Nice to see you." and got["teach"] is None
    db.puzzle_attempts.rows.append({"user_id": "asha", "puzzle_id": "p1", "at": datetime.now(timezone.utc), "correct": True})
    got = home(db)
    assert got["decided_by"] == "plain" and got["updating"] is True


def test_a_bad_ai_answer_changes_nothing(db):
    student(db); with_game(db); with_mistake(db)
    home(db)

    async def llm(system, user, **kw):
        return "sorry, I can't"
    assert run(hc.think(db, "asha", "k", {"list": OPTIONS}, llm)) is None
    assert home(db)["decided_by"] == "plain"


def test_the_brief_holds_no_name_and_no_chess(db):
    student(db); with_game(db); with_mistake(db)
    brief = hc._brief([hop.play_option("ready")], [], {"title": "Keeping your pieces safe"}, None, None, NOW)
    assert "Asha" not in json.dumps(brief) and "fen" not in json.dumps(brief)
