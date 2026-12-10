"""Made-up students for building Home's page, as the real code answers them.

    cd backend && python scripts/home_fixture.py > HOME_fixture.json

No database, no AI. Run it again after changing anything Home says, so the
page is never built on words or fields the code doesn't send.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, ".."), os.path.join(HERE, "..", "tests")]

import test_home_coach as t  # noqa: E402
from routes import academy  # noqa: E402
from services import area_practice_links as links  # noqa: E402
from services import home_coach as hc  # noqa: E402
from services import home_lesson as hl  # noqa: E402


async def _supply(_db, _user_id, pattern):
    return pattern == "piece_safety"

links._has_pool_supply = _supply


def fresh():
    db = academy.db = t.DB()
    return db


def asha(**game):
    """A student with one read game, one mistake in it, and something to work on."""
    db = fresh()
    t.student(db)
    t.with_game(db, **{"days": 9, **game})
    t.with_mistake(db)
    db.player_coach_files.rows.append({"user_id": "asha", "habit": {
        "rule": "Before you let go of a piece, look at what could take it on its new square.", "practice_key": "piece_safety",
        "kind": "piece_safety", "label": "Keeping your pieces safe", "since": t.NOW.isoformat()}})
    t.home(db)
    return db


def noticed():
    """The same student, who also did something good in that game."""
    db = asha()
    t.good_move(db)
    return db


def back_again():
    """Here two days ago, and has won a game since."""
    db = noticed()
    db.games.rows.append({**db.games.rows[0], "game_id": "g2", "result": "1-0", "user_color": "black",
                          "played_at_utc": t.NOW - t.timedelta(hours=3)})
    db.games.rows[-1]["result"] = "0-1"                # won, with Black
    db.users.rows[0]["home_coach"]["seen_at"] = (t.NOW - t.timedelta(days=2)).isoformat()
    return db


def pins(**pool):
    db = fresh()
    t.missed(db, "pin")
    t.in_the_pool(db, **pool)
    t.home(db)
    return db


def steps(db, *answers, pid="game_g1_m4"):
    out = None
    for step, kw in answers:
        out = t.answer(db, step, pid=pid, **kw)
    return out


def homes():
    db = fresh(); t.student(db)
    out = {"beginner_no_games": t.home(db), "regular_student": t.home(noticed())}
    db = asha(); t.run(hc.position_hint(db, "asha", "game_g1_m4")); steps(db, ("move", {"move": "d1e2"}))
    out["just_finished"] = t.home(db)
    db = fresh(); t.student(db, self_assessed_level="plays_regularly"); out["plays_but_no_games_yet"] = t.home(db)
    out["from_the_diagnostic"] = t.home(pins())
    out["a_game_just_played"] = t.home(asha(days=0.1, result="1-0"))
    out["back_after_two_days"] = t.home(back_again())
    return out


def position_answers():
    play, reply, thought = (lambda m: ("move", {"move": m})), (lambda m: ("reply", {"move": m})), ("thought", {"choice": "miscounted"})
    dx = dict(pid="dx:pin:pin1")
    return {
        "right": steps(asha(), play("f3g1")),
        "not_yet_then_play_their_reply": steps(asha(), play("f3d4")),
        "the_same_move_as_in_the_game": steps(asha(), play("f3g5")),
        "reply_found_then_one_question": steps(asha(), play("f3g5"), reply("d8g5")),
        "thought_answered": steps(asha(), play("f3g5"), reply("d8g5"), thought),
        "reply_not_found": steps(asha(), play("f3g5"), reply("a7a6")),
        "cannot_tell": steps(asha(), play("a2a3")),
        "diagnostic_right": steps(pins(), play("a1e1"), **dx),
        "diagnostic_good_move": steps(pins(right=("a1a6",)), play("a1a6"), **dx),
        "diagnostic_try_again": steps(pins(), play("g1f1"), **dx),
        "diagnostic_shown_then_one_question": steps(pins(), play("g1f1"), play("g1h1"), **dx),
    }


def lessons():
    views, answers, me = {}, {}, {"user_id": "asha"}

    def say(payload):
        return t.run(hl.answer(db, me, {"session_id": view["session_id"], "item_id": payload[0], "answer": payload[1]}))

    def go():
        return t.run(hl.next_item(db, me, {"session_id": view["session_id"]}))

    # the level check: not started, then a choice, then its end
    db = fresh(); t.student(db)
    views["not_started"] = t.run(hl.lesson_state(db, me))["view"]
    view = t.run(hl.start(db, me))
    answers["skipped"] = say((view["current"]["id"], {"skip": True}))
    view = go(); views["a_question_with_buttons"] = view
    answers["a_choice"] = say((view["current"]["id"], {"choice": view["current"]["options"][0]["id"]}))
    while not view["finished_at"]:
        if not view["current"]["finished"]:
            say((view["current"]["id"], {"skip": True}))
        view = go()
    views["level_check_finished"] = view

    # the rook: right, wrong (with where to look), shown
    db, me = fresh(), {"user_id": "asha", "self_assessed_level": "learning_moves"}
    t.student(db, self_assessed_level="learning_moves")
    view = t.run(hl.start(db, me))
    answers["right"] = say((view["current"]["id"], {"square": "d4"}))
    view = go(); views["rook_lesson"] = view
    answers["one_of_several_found"] = say((view["current"]["id"], {"square": "d5"}))
    answers["wrong"] = say((view["current"]["id"], {"square": "e5"}))
    say((view["current"]["id"], {"square": "f6"}))
    answers["shown"] = say((view["current"]["id"], {"reveal": True}))

    # a lesson that starts by watching, then a move to play
    for name, kind in (("demonstration", "show"), ("stars", "stars"), ("a_move_to_play", "move_goal"), ("a_small_game", "game")):
        from services import first_steps as fs
        cls, n = next((c, n) for c in fs.classes() for n, i in enumerate(c["items"]) if i["kind"] == kind and not i.get("recall_only"))
        refs = [{"owner": cls["id"], "item_id": i["id"], "part": i["part"]} for i in cls["items"] if not i.get("recall_only")]
        views[name] = hl.for_home(academy._session_view({
            "session_id": "cls_made_up", "kind": "class", "class_id": cls["id"], "title": cls["title"], "items": refs,
            "index": next(x for x, r in enumerate(refs) if r["item_id"] == cls["items"][n]["id"]), "item_state": {}}))
    return views, answers


if __name__ == "__main__":
    views, lesson_answers = lessons()
    text = json.dumps({"about": "Made up. Written by backend/scripts/home_fixture.py from Home's real code.", "home": homes(),
                       "position_answers": position_answers(), "lesson_views": views, "lesson_answers": lesson_answers},
                      indent=1, ensure_ascii=False, default=str)
    sys.stdout.reconfigure(encoding="utf-8")
    print(text)
