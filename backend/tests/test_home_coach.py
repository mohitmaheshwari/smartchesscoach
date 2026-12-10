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
    assert got["do_next"]["href"] == "/diagnostic"                             # never asked yet, so ask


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
    assert t["say"] == "You had White here, in one of your own games."
    text = json.dumps(got)
    assert "target_moves" not in text and "Qxg5" not in text and "cp" not in text.replace("cp_", "cp")
    assert home(db)["teach"]["position_id"] == t["position_id"]               # it stays put


def test_a_safe_move_is_right_and_recorded_where_progress_reads(db):
    student(db); with_game(db); with_mistake(db); home(db)
    out = answer(db, "move", move="d1e2")
    assert out["verdict"] == "right" and out["finished"] and out["say"].startswith("Yes. Your queen is safe on e2.")
    assert out["say"].endswith("In the game you put your knight on g5, where they could take it.")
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


@pytest.mark.parametrize("topic,fen,played,target,found", [
    (hm.SAFETY, FEN, "f3g5", [], "d1e2"), (hm.THREATS, MATE_THREAT, "a7a6", [], "g7g6"),
    (hm.TACTIC, "4k3/8/8/3q4/8/2N5/8/4K3 w - - 0 1", "e1e2", ["c3d5"], "c3d5")])
def test_the_question_is_asked_before_anything_is_given_away(topic, fen, played, target, found):
    m = _moment(topic, fen, played_before_uci=played, target_moves=target)
    asked = hm.view(m)
    words = (asked["say"] + asked["step"]["ask"] + hop.position_option(m)["why"]).lower()
    san = chess.Board(fen).san(chess.Move.from_uci(played)).lower()
    for told in (san, played[2:4], "take", "threat", "check", "safe", "better", "wanted", "stop"):
        assert told not in words
    out, _, _ = hm.play(m, "move", move=found)
    assert out["verdict"] == "right" and "In the game you" in out["say"]        # told after they've moved


def test_making_the_same_move_again_is_said():
    m = _moment(hm.SAFETY, FEN, played_before_uci="f3g5")
    out, _, _ = hm.play(m, "move", move="f3g5")
    assert out["say"] == "That's what you played in the game too. That square isn't safe. Let's see why."
    out, _, _ = hm.play(_moment(hm.SAFETY, FEN, played_before_uci="f3g5"), "move", move="f3d4")
    assert "game" not in out["say"]                                            # not told while there's something to find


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


def good_move(db, uid="asha", game="g1", n=9):
    """Their rook stood unguarded on d5, and Asha's bishop took it."""
    db.move_observations.rows.append({
        "user_id": uid, "game_id": game, "move_number": n, "fen_before": LOOSE_ROOK, "move_san": "Bxd5",
        "move_uci": "c4d5", "color": "white", "derived_at": NOW, "punished_opponent_blunder": True,
        "opponent_previous": {"move_san": "Rd5"}})


LOOSE_ROOK = "r5k1/ppp2ppp/8/3r4/2B5/8/PPP2PPP/R3R1K1 w - - 0 18"


def test_a_good_move_of_theirs_is_noticed(db):
    student(db); with_game(db, days=9); good_move(db)
    assert home(db)["noticed"] == [{"kind": "good", "text": "You spotted that their rook was loose and took it.",
                                    "href": "/game/g1?move=9"}]


@pytest.mark.parametrize("theirs,said", [
    ("Rd5", True), ("R8d5", True), ("O-O", True), ("Qxb2", True),
    ("Rxd5", False), ("Rxd5+", False), ("R8xd5", False), ("cxd5", False), ("e8d8", False), ("", False), (None, False)])
def test_taking_back_is_not_spotting_a_loose_piece(theirs, said):
    from services.caption_pipeline import build_strength_note
    note = build_strength_note("punished_opponent_blunder", {
        "fen_before": LOOSE_ROOK, "move_san": "Bxd5", "move_uci": "c4d5", "opponent_previous": {"move_san": theirs}})
    assert ("loose" in note["text"]) is said


def test_a_guarded_piece_was_not_loose():
    from services.caption_pipeline import build_strength_note
    note = build_strength_note("punished_opponent_blunder", {
        "fen_before": "r5k1/pp3ppp/2p5/3r4/2B5/8/PPP2PPP/R3R1K1 w - - 0 18", "move_san": "Bxd5", "move_uci": "c4d5",
        "opponent_previous": {"move_san": "Rd5"}})
    assert "loose" not in note["text"]


@pytest.mark.parametrize("game,line", [
    ({"result": "1-0"}, "You won your last game, with White."),
    ({"result": "1/2-1/2"}, "You drew your last game, with White."),
    ({"result": "0-1"}, "You lost your last game, with White. I've read it, so we can look at it together.")])
def test_a_student_with_recent_games_always_gets_one_true_personal_line(db, game, line):
    student(db); with_game(db, days=3, **game)
    got = home(db)
    assert [n["text"] for n in got["noticed"]] == [line]                      # first visit, nothing else to say
    db.users.rows[0]["home_coach"]["seen_at"] = (NOW - timedelta(days=2)).isoformat()
    got = home(db)
    assert got["noticed"] or got["news"]                                       # back again, with nothing new


def test_the_greeting_says_which_games_were_read(db):
    student(db); with_game(db, days=3); with_game(db, days=2, game_id="g2")
    assert home(db)["greeting"] == "Good to see you, Asha. I've read your last two games."
    db.users.rows[0]["home_coach"]["seen_at"] = (NOW - timedelta(days=1)).isoformat()
    assert home(db)["greeting"] == "Good to see you, Asha."                    # said once, not every visit


def test_a_game_not_read_yet_is_not_called_read(db):
    student(db); with_game(db, days=3); with_game(db, days=2, game_id="g2", is_analyzed=False)
    assert home(db)["greeting"] == "Good to see you, Asha."


def test_the_question_says_which_piece_and_nothing_more():
    def ask(fen, played):
        return hm.view(_moment(hm.SAFETY, fen, played_before_uci=played))["step"]["ask"]
    assert ask(FEN, "f3g5") == "You moved your knight from f3. I'd have put it somewhere else. Where would you put it?"
    one = FEN.replace("RNBQK2R", "R1BQK2R")
    assert ask(one, "f3g5") == "You moved your knight. I'd have put it somewhere else. Where would you put it?"
    # Every square it can reach loses it, so "where would you put it?" has no answer.
    assert ask("4k3/8/8/8/p7/3p4/8/N3K3 w - - 0 1", "a1b3") == (
        "You moved your knight. I'd have left it where it was. What would you play?")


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
def event(kind="position", outcome="alone", minutes=2, **kw):
    return {"kind": kind, "key": "k", "at": NOW - timedelta(minutes=minutes), "outcome": outcome, "text": "You did something.",
            "href": None, "topic": "piece_safety", **kw}


def brief_for(*events):
    options = hop.rank([hop.position_option({"situation": {"topic_key": "piece_safety", "position_id": "p"}}),
                        hop.practice_option("piece_safety", {"href": "/x", "label": "x"}), dict(hop.COUNT),
                        hop.play_option("ready"), dict(hop.WATCH)], list(events), now=NOW)
    return hc._brief(options, list(events), {"title": "Keeping your pieces safe"}, None, None, NOW)


@pytest.mark.parametrize("why", [
    "Play Nf3 and take the queen.", "You always lose pieces.", "You rushed because you were nervous.", "Your knight was hanging.",
    "You are 40% better.", "Great work!", "", "word " * 60, "This is a habit of yours.", "You mastered this.",
    "You saw the danger here, so let's look again.", "You missed it in your game."])
def test_words_that_may_not_be_printed(why):
    b = brief_for()
    assert hc.check({"id": b["usual choice"]["id"], "why": why, "greeting": "Hello."}, b)[0] is None


def test_the_ai_can_only_pick_from_the_list():
    b = brief_for()
    assert hc.check({"id": "opening:made_up", "why": "Let's look at this together."}, b)[1] == "not one of the choices"
    got, _ = hc.check({"id": b["usual choice"]["id"], "why": "Let's try it for real.", "greeting": "You are a blunder."}, b)
    assert got == {"id": b["usual choice"]["id"], "why": "Let's try it for real.", "greeting": ""}


def test_after_finding_it_alone_the_same_again_is_not_a_choice():
    b = brief_for(event())
    ids = [b["usual choice"]["id"]] + [o["id"] for o in b["other choices"]]
    assert ids[0] == "play:new" and not any(i.startswith("position") or i == "practice:piece_safety" for i in ids)
    again = brief_for(event(outcome="with_help"))
    assert again["usual choice"]["id"] == "practice:piece_safety"


def test_a_success_has_to_be_said():
    b = brief_for(event())
    pick = {"id": "play:new", "greeting": "Ready?"}
    assert hc.check({**pick, "why": "We're working on keeping your pieces safe, so let's play."}, b)[1] == "doesn't say what went well"
    assert hc.check({**pick, "why": "You found that on your own, so let's try it in a real match."}, b)[0]


def test_a_different_choice_needs_the_students_own_evidence():
    b = brief_for(event(outcome="tried", cause="miscounted"))
    other = b["other choices"][0]["id"]
    say = {"id": other, "why": "You saw it and worked it out wrong, so let's slow down on one.", "greeting": ""}
    assert hc.check(say, b)[0] is None and hc.check({**say, "because": "working on"}, b)[0] is None
    assert hc.check({**say, "because": "e1"}, b)[0]


def test_the_first_release_is_the_rules_alone(db, monkeypatch):
    student(db); with_game(db, days=9); with_mistake(db)
    monkeypatch.setattr(hc, "_start", lambda *a: pytest.fail("the AI was asked"))
    got = home(db)
    assert got["decided_by"] == "plain" and got["updating"] is False
    last = db.users.rows[0]["home_coach"]["last"]                               # an answer left from before is not used
    db.users.rows[0]["home_coach"]["ai"] = {"id": "watch", "key": last["key"], "why": "x", "greeting": "y"}
    assert home(db)["decided_by"] == "plain"


def test_the_ais_pick_stands_until_something_happens(db, monkeypatch):
    monkeypatch.setattr(hc, "USE_AI", True)
    student(db); with_game(db, days=9); with_mistake(db)
    started = []
    monkeypatch.setattr(hc, "_start", lambda _db, uid, key, brief: started.append((key, brief)) or True)
    assert home(db)["updating"] is True
    key, brief = started[-1]
    watch = brief["other choices"][-1]["id"]

    async def llm(system, user, **kw):
        return json.dumps({"id": watch, "because": "e1", "why": "Let's start somewhere quiet today.", "greeting": "Nice to see you."})
    assert run(hc.think(db, "asha", key, brief, llm))
    got = home(db)
    assert (got["do_next"]["id"], got["decided_by"], got["updating"]) == (watch, "coach", False)
    assert got["greeting"] == "Nice to see you." and got["teach"] is None
    db.puzzle_attempts.rows.append({"user_id": "asha", "puzzle_id": "p1", "at": datetime.now(timezone.utc), "correct": True})
    got = home(db)
    assert got["decided_by"] == "plain" and got["updating"] is True


def test_a_bad_ai_answer_changes_nothing(db):
    student(db); with_game(db); with_mistake(db)
    home(db)

    async def llm(system, user, **kw):
        return "sorry, I can't"
    assert run(hc.think(db, "asha", "k", brief_for(), llm)) is None
    assert home(db)["decided_by"] == "plain"


def test_the_brief_holds_no_name_and_no_chess(db):
    student(db); with_game(db); with_mistake(db)
    brief = hc._brief([hop.play_option("ready")], [], {"title": "Keeping your pieces safe"}, None, None, NOW)
    assert "Asha" not in json.dumps(brief) and "fen" not in json.dumps(brief)


# ---------------------------------------------------------------------------
# the diagnostic
# ---------------------------------------------------------------------------
def saw(monkeypatch, nxt, alone=(), leads=True, run="finished"):
    """Stand in for services/diagnostic_reader.py, in the shape it promises."""
    import types

    async def load(_db, _uid, analyzed_games=None):
        return {"answered": 3 if run == "finished" or nxt else 0, "run": run, "leads": leads and (analyzed_games or 0) < 10,
                "next": nxt, "ideas": [{"key": k, "showed": "alone", "sure": True} for k in alone]}
    mod = types.ModuleType("services.diagnostic_reader")
    mod.load_diagnostic_reading, mod.GAMES_LEAD_AT = load, 10
    monkeypatch.setitem(sys.modules, "services.diagnostic_reader", mod)


THREATS = {"kind": "lesson", "idea": "threat_response", "name": "Answering threats", "say": "Let's learn how to answer a threat.",
           "practice_href": "/training/pattern/ignore_threat"}


def test_the_diagnostic_picks_a_beginners_first_lesson(db, monkeypatch):
    student(db)
    saw(monkeypatch, THREATS, alone=["fork"])
    got = home(db)
    assert got["teach"]["session"]["class_id"] == "threats"                    # not the level check, not the rook
    assert "questions you answered" in got["do_next"]["why"]
    assert run(hl.start(db, {"user_id": "asha"}))["class_id"] == "threats"     # and that is the one that starts


def test_one_miss_is_not_a_lesson(db, monkeypatch):
    student(db)
    saw(monkeypatch, {**THREATS, "kind": "ask_again"})
    assert home(db)["teach"]["session"]["kind"] == "placement"


def test_the_diagnostic_is_the_focus_until_there_are_games(db, monkeypatch):
    from services.coaching_objective import active_objective

    student(db)
    puzzles(db, "defensiveMove")
    saw(monkeypatch, THREATS)
    got = run(active_objective(db, "asha"))
    assert (got["topic_key"], got["title"], got["chosen_from"]) == ("king_safety", "Answering threats", "diagnostic")
    for n in range(10):
        db.games.rows.append({"user_id": "asha", "game_id": f"g{n}", "is_analyzed": True})
    assert run(active_objective(db, "asha")) is None                           # nothing else known here: games lead
    saw(monkeypatch, {**THREATS, "kind": "ask_again"})
    db.games.rows.clear()
    assert run(active_objective(db, "asha")) is None                           # a question is not a focus


def test_a_new_player_is_offered_the_diagnostic_and_only_once(db, monkeypatch):
    student(db, self_assessed_level="plays_regularly")
    saw(monkeypatch, None, run="none")
    assert home(db)["do_next"]["href"] == "/diagnostic"
    saw(monkeypatch, None, run="skipped")
    assert home(db)["do_next"]["href"] != "/diagnostic"                        # skipped it: not asked again


def test_an_empty_practice_page_is_never_offered(db, monkeypatch):
    student(db, self_assessed_level="plays_regularly")
    saw(monkeypatch, {**THREATS, "idea": "calculation", "practice_href": "/training/pattern/calculation_depth"})
    assert home(db)["do_next"]["kind"] == "play"


def test_home_works_with_no_diagnostic_reader(db, monkeypatch):
    monkeypatch.setitem(sys.modules, "services.diagnostic_reader", None)
    student(db)
    assert home(db)["teach"]["session"]["kind"] == "placement"


# ---------------------------------------------------------------------------
# the thing we're working on, in a real game; time; openings
# ---------------------------------------------------------------------------
def test_a_new_game_where_it_came_up(db):
    student(db); with_game(db)
    assert run(hc._applied(db, "asha", "piece_safety", "g1")) is None          # it didn't come up: say nothing
    db.move_observations.rows.append({"user_id": "asha", "game_id": "g1", "move_number": 12,
                                      "destination_safety_exact": {"outcome": "handled", "fires": False}})
    got = run(hc._applied(db, "asha", "piece_safety", "g1"))
    assert got["went_well"] and got["href"] == "/game/g1?move=12"
    with_mistake(db)
    assert not run(hc._applied(db, "asha", "piece_safety", "g1"))["went_well"]
    assert run(hc._applied(db, "ben", "piece_safety", "g1")) is None           # somebody else's game


def test_working_on_time_gets_a_game_with_time_to_think():
    o = hop.clock_option("time_management", None)
    assert o["rank"] > 68 and o["href"] == "/play-with-coach"
    assert hop.clock_option("piece_safety", None) is None


def test_looking_at_an_opening_is_not_learning_it():
    learning = {"objectives": [{"bucket": "studied", "href": "/openings/x", "lesson_key": "x", "opening_name": "Italian Game"}]}
    options = [hop.opening_option(learning), hop.play_option("ready"), dict(hop.WATCH)]
    looked = [event("opening", "opened", 20)]
    best = hop.rank(options, looked, now=NOW)[0]
    assert best["kind"] == "opening" and best["why"] == "You've looked at this one. Now find the move yourself."


def test_not_trusting_it_is_its_own_answer():
    m = _moment(hm.TACTIC, "6k1/5ppp/8/8/8/8/5PPP/3R2K1 w - - 0 1", target_moves=["d1d8"])
    hm.play(m, "move", move="g2g3"); hm.play(m, "move", move="h2h3")
    _, _, facts = hm.play(m, "thought", choice="doubted")
    assert facts["cause"] == "doubted"
    with pytest.raises(hm.CannotAnswer):
        m2 = {**_moment(hm.SAFETY, FEN), "waiting": "thought"}
        hm.play(m2, "thought", choice="doubted")                               # only asked where it makes sense


# ---------------------------------------------------------------------------
# the diagnostic, read by the real reader (services/diagnostic_reader.py)
# ---------------------------------------------------------------------------
_FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "diagnostic_students.json")
SAVED = {s["name"]: s for s in json.load(open(_FIXTURE, encoding="utf8"))["students"]}


def took(db, name, uid="asha", games=None, level=None):
    """This student, with a made-up student's saved answers."""
    student(db, uid, self_assessed_level=level)
    saved = SAVED[name]["saved"]
    db.diagnostic_sessions.rows += [{"user_id": uid, **s} for s in saved["sessions"]]
    db.diagnostic_probe_attempts.rows += [{"user_id": uid, **p} for p in saved["probes"]]
    for n in range(min(saved["analyzed_games"] if games is None else games, 12)):
        with_game(db, uid, days=n + 9, game_id=f"g{n}")


def puzzles(db, *themes):
    db.lichess_puzzles.rows += [{"puzzle_id": t, "themes": t, "rating": 1200} for t in themes]


def test_a_shown_weakness_is_the_focus_everywhere(db):
    from services.coaching_objective import active_objective

    took(db, "Asha", level="plays_regularly")
    puzzles(db, "pin")
    got = home(db)
    assert got["focus"]["title"] == "Pins" and got["focus"]["why"] == "It comes from the positions you tried."
    assert got["focus"]["title"] == run(active_objective(db, "asha"))["title"]
    assert got["do_next"]["href"].startswith("/training/theme/theme-pin")      # puzzles about pins, not tactics in general
    assert got["focus"]["href"] == got["do_next"]["href"]


def test_it_goes_to_the_practice_when_there_is_some(db, monkeypatch):
    from services import area_practice_links as apl

    async def yes(_db, _uid, pattern):
        return pattern == "pin"
    monkeypatch.setattr(apl, "_has_pool_supply", yes)
    took(db, "Asha", level="plays_regularly")
    got = home(db)["do_next"]
    assert got["href"] == "/training/pattern/pin" and got["why"].startswith("Let's learn how to find a pin.")


def test_nine_games_then_ten(db):
    from services.coaching_objective import active_objective

    took(db, "Asha", games=9)
    puzzles(db, "pin")
    assert run(active_objective(db, "asha"))["chosen_from"] == "diagnostic"
    with_game(db, days=30, game_id="g_ten")
    assert run(active_objective(db, "asha")) is None


@pytest.mark.parametrize("name", [n for n, s in SAVED.items() if (s["reading"]["next"] or {}).get("kind") != "lesson"])
def test_anything_less_than_a_shown_weakness_is_no_focus(db, name):
    from services.coaching_objective import active_objective

    took(db, name)
    assert run(active_objective(db, "asha")) is None and home(db)["focus"] is None


@pytest.mark.parametrize("name", list(SAVED))
def test_home_opens_for_each_of_them_and_names_no_weakness_it_should_not(db, name):
    took(db, name)
    got = home(db)
    assert got["do_next"]["title"] and got["do_next"]["why"] and "weak" not in json.dumps(got).lower()


def test_skipped_or_left_is_never_a_weakness(db):
    from services.coaching_objective import active_objective

    student(db, self_assessed_level="plays_regularly")
    db.diagnostic_sessions.rows.append({"user_id": "asha", "version": 2, "status": "abandoned", "opening_tier": "mid",
                                        "started_at": NOW.isoformat(), "attempts": [
        {"concept": "pin", "tier": "mid", "verdict": v, "puzzle_id": p, "attempted_at": NOW.isoformat()}
        for v, p in (("SKIPPED", "a"), (None, "b"), ("MISSING", "c"))]})
    assert run(active_objective(db, "asha")) is None                           # one real miss: a question
    assert home(db)["focus"] is None


def test_a_beginner_who_solved_some_skips_the_level_check(db):
    took(db, "Asha")
    got = home(db)["teach"]["session"]
    assert got["kind"] == "class" and got["class_id"] == "checkmate"           # pins have no lesson of their own


def test_one_lucky_tap_does_not_skip_the_first_lessons(db):
    took(db, "Ben", games=0)                                                   # one yes/no fork question right
    assert home(db)["teach"]["session"]["kind"] == "placement"


def test_one_students_answers_are_not_anothers(db):
    took(db, "Asha", uid="ben", level="plays_regularly")
    student(db)
    assert home(db)["focus"] is None and home(db)["teach"]["session"]["kind"] == "placement"


# ---------------------------------------------------------------------------
# what we name, we teach (services/diagnostic_teaching.py)
# ---------------------------------------------------------------------------
PIN = "4k3/8/4n3/8/8/8/5PPP/R5K1 w - - 0 1"                                     # Re1 pins the knight


def in_the_pool(db, puzzle_id="pin1", concept="pin", fen=PIN, line=("a1e1", "e8d7", "e1e6"), right=()):
    """One position the diagnostic could have asked, every legal move graded."""
    from services.diagnostic_service import DIAGNOSTIC_GRADE_VERSION, diagnostic_grade_fingerprint

    grades = {m.uci(): {"verdict": "UNDERSTOOD" if m.uci() in (line[0], *right) else "MISSING", "cp_loss": 0, "eval_after_cp": 0}
              for m in chess.Board(fen).legal_moves}
    doc = {"puzzle_id": puzzle_id, "concept": concept, "fen": fen, "moves": list(line), "puzzle_rating": 1200,
           "grade_version": DIAGNOSTIC_GRADE_VERSION,
           "step_grades": [{"step": 0, "fen": fen, "solution_uci": line[0], "grade_by_uci": grades}]}
    db.diagnostic_pool.rows.append({**doc, "grade_fingerprint": diagnostic_grade_fingerprint(doc)})


def missed(db, *ideas, uid="asha", level="plays_regularly"):
    """A student who missed each of these twice, the first one first."""
    student(db, uid, self_assessed_level=level)
    db.diagnostic_sessions.rows.append({
        "user_id": uid, "version": 2, "status": "complete", "opening_tier": "mid", "started_at": NOW.isoformat(),
        "attempts": [{"concept": i, "tier": "low", "verdict": "MISSING", "puzzle_id": f"{i}{n}", "attempted_at": NOW.isoformat()}
                     for i in ideas for n in (1, 2)]})


def test_every_idea_has_something_or_is_known_not_to():
    """If the diagnostic learns a new idea, somebody has to decide what teaches it."""
    from services import diagnostic_teaching as dt
    from services.diagnostic_reader import IDEAS
    from services.topic_practice_themes import blurb_for, themes_for

    taught = {**dt.PUZZLES, **dt.LESSONS, **dt.PAGES}
    assert set(IDEAS) - set(taught) == {"opponent_reply", "piece_activity"}
    assert all(themes_for(t) and blurb_for(t) for t in dt.PUZZLES.values())
    assert all(dt.lesson(i) for i in (*dt.LESSONS, *dt.PAGES))


def test_with_no_puzzles_the_one_they_missed_is_taught_on_the_board(db):
    missed(db, "pin")
    in_the_pool(db)
    got = home(db)
    assert got["focus"]["title"] == "Pins" and got["focus"]["href"] is None
    assert got["do_next"]["id"] == "position:dx:pin:pin1" and got["do_next"]["where"] == "here"
    t = got["teach"]
    assert (t["about"], t["from_game"], t["orientation"]) == ("Pins", False, "white")
    assert "your own game" not in json.dumps(t) and "e1" not in json.dumps(t)  # no answer in the page


def test_a_missed_one_found_alone_is_explained_and_recorded(db):
    missed(db, "pin")
    in_the_pool(db)
    home(db)
    got = answer(db, "move", pid="dx:pin:pin1", move="a1e1")
    assert got["verdict"] == "right" and got["say"] == "Yes! Re1. If they play Kd7, you can take their knight on e6."
    row = db.training_solve_attempts.rows[-1]
    assert row["solved"] and row["pattern_type"] == "missed_tactic" and row["position_id"] == "dx:pin:pin1"
    event = run(ha.recent(db, "asha"))[0]
    assert event["text"] == "You solved a position about pins, on your own." and event["outcome"] == ha.ALONE
    assert home(db)["do_next"]["id"] != "position:dx:pin:pin1"                  # not the same one again


def test_a_missed_one_missed_again_is_shown_and_then_asked_about(db):
    missed(db, "pin")
    in_the_pool(db)
    home(db)
    got = answer(db, "move", pid="dx:pin:pin1", move="a1a8")
    assert got["verdict"] == "not_yet" and "line" in got["say"] and got["next"]["step"] == "move"
    got = answer(db, "move", pid="dx:pin:pin1", move="g1f1")
    assert got["verdict"] == "shown" and "Re1. If they play Kd7" in got["say"] and got["next"]["step"] == "thought"
    assert home(db)["teach"]["position_id"] == "dx:pin:pin1"                    # halfway: it waits for them
    got = answer(db, "thought", pid="dx:pin:pin1", choice="not_seen")
    assert got["finished"] and db.training_solve_attempts.rows[-1]["cause"] == "not_seen"


def test_another_good_move_is_praised_not_marked_wrong(db):
    missed(db, "pin")
    in_the_pool(db, right=("a1a6",))
    home(db)
    got = answer(db, "move", pid="dx:pin:pin1", move="a1a6")
    assert got["verdict"] == "good_move" and not db.training_solve_attempts.rows[-1]["solved"]


def test_a_position_that_changed_since_is_not_used(db):
    missed(db, "pin")
    in_the_pool(db)
    db.diagnostic_pool.rows[0]["fen"] = FEN                                     # no longer what was checked
    assert home(db)["focus"] is None


def test_what_nothing_can_teach_waits_and_the_next_one_is_named(db):
    from services.coaching_objective import active_objective

    missed(db, "fork", "pin")
    puzzles(db, "pin")
    got = home(db)
    assert got["focus"]["title"] == "Pins" and got["do_next"]["href"].startswith("/training/theme/theme-pin")
    assert run(active_objective(db, "asha"))["title"] == "Pins"                 # Progress agrees
    puzzles(db, "fork")
    assert home(db)["focus"]["title"] == "Forks"                                # the first one comes back


def test_with_nothing_to_teach_nothing_is_named(db):
    missed(db, "pin")
    assert home(db)["focus"] is None


def test_their_best_reply_is_played_for_them(db):
    from services.detector_probe import load_item_bank

    item = next(i for i in load_item_bank().values() if i.task == "opponent_reply")
    student(db, self_assessed_level="plays_regularly")
    others = [i for i in load_item_bank().values() if i.task == "opponent_reply"][:2]
    db.diagnostic_probe_attempts.rows += [{"user_id": "asha", "item_id": i.item_id, "verdict": "incorrect",
                                           "created_at": NOW.isoformat()} for i in others]
    reading = {"leads": True, "next": {"kind": "lesson", "idea": "opponent_reply", "name": "Their best reply", "say": "x"}}
    from services import diagnostic_teaching as dt
    s = run(dt.missed_position(db, "asha", "opponent_reply"))
    assert run(dt.pick(db, "asha", reading))["link"] is None and s["theirs"]
    v = hm.view({"situation": s})
    assert v["step"]["side_to_move"] != v["orientation"]                        # their own side stays at the bottom
    moment = {"situation": s, "user_id": "asha"}
    wrong = next(m.uci() for m in chess.Board(s["fen"]).legal_moves if m.uci() != s["target_moves"][0])
    got, _, _ = hm.play(moment, "move", move=wrong)
    assert got["verdict"] == "shown" and "better" not in got["say"]             # theirs may be as good; it isn't called worse
    assert item


@pytest.mark.parametrize("line,theirs,want", [
    (("a1e1", "e8d7", "e1e6"), False, "If they play Kd7, you can take their knight on e6."),
    (("a1e1",), False, ""),
])
def test_the_answer_is_explained_from_its_own_moves(line, theirs, want):
    from services import diagnostic_teaching as dt

    assert dt.explain({"fen": PIN, "line": list(line), "theirs": theirs}) == want


def test_a_tactic_in_a_game_is_not_called_the_pin_they_missed(db):
    missed(db, "pin")
    puzzles(db, "pin")
    with_game(db, days=0.1)
    db.move_observations.rows.append({"user_id": "asha", "game_id": "g1", "move_number": 9, "derived_at": NOW,
                                      "tactic_opportunity": {"free_material": {"coachable": True}}})
    assert "What we're working on" not in json.dumps(home(db))


OPTIONS = [hop._option("practice", "pin", "p", "w", "b", rank=50), hop._option("play", "new", "t", "w", "b", rank=80)]


def test_what_we_are_working_on_comes_first_unless_they_did_something():
    on, other = {**OPTIONS[0], "about": True}, OPTIONS[1]
    assert hop.rank([on, other], [])[0]["id"] == on["id"]
    assert hop.rank([on, {**other, "first": True}], [])[0]["id"] == other["id"]           # a game of theirs is waiting
    assert hop.rank(OPTIONS, [])[0]["id"] == other["id"]                                  # nothing named
    assert hop.rank([on, other], [], opened={"id": on["id"], "count": 2})[0]["id"] == other["id"]
    done = [{"kind": "puzzles", "outcome": ha.NOT_SCORED, "all_right": True, "at": NOW, "key": "", "topic": "theme-pin"}]
    assert hop.rank([on, other], done)[0]["id"] == other["id"]                            # went well: take it to a game


def test_the_ai_stays_with_what_we_are_working_on():
    on, other = {**OPTIONS[0], "rank": 70, "about": True}, OPTIONS[1]
    assert [o["id"] for o in hc.fair_choices([on, other], [], NOW)] == [on["id"]]


def test_a_position_about_something_else_is_not_offered():
    assert hm.topics_to_try("missed_tactic") == ["missed_tactic"] and hm.topics_to_try("endgame") == []
    assert hm.topics_to_try(None) == ["piece_safety"] == hm.topics_to_try("time_management")
