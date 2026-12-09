"""T1 section 9: what the student does changes what the coach recommends next.

The tests drive the real routes against an in-memory stand-in for Mongo, so
the chain from a finished lesson to the next recommendation is the one that
ships.
"""
import asyncio
import copy
import json
import os
import sys
import types
from datetime import timedelta

import chess
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services import opening_coach as oc  # noqa: E402
from services import opening_learning as ol  # noqa: E402
from tests.test_opening_coach import (  # noqa: E402
    NOW, SCOTCH_FEN, SCOTCH_PGN, _Coll, _DB, _assert_plain, _game, _habit,
)

KEY = "opening:white:e4 Nf3:Ng5"
USER = types.SimpleNamespace(user_id="u1")
GOOD_PGN = SCOTCH_PGN.replace("4. Ng5", "4. Bc4")
OTHER_PGN = SCOTCH_PGN.replace("4. Ng5", "4. Nxd4")


def _dig(doc, path, make=False):
    *parents, leaf = path.split(".")
    for part in parents:
        if part not in doc:
            if not make:
                return None, leaf
            doc[part] = {}
        doc = doc[part]
    return doc, leaf


class _Writable(_Coll):
    async def insert_one(self, doc):
        self.rows.append(copy.deepcopy(doc))

    async def update_one(self, query, update, upsert=False):
        plain = {k: v for k, v in query.items() if not k.startswith("_")}
        guard = next(((k, v["$ne"]) for k, v in query.items() if k.startswith("_")), None)
        row = next((r for r in self.rows if all(r.get(k) == v for k, v in plain.items())), None)
        if row is None:
            if not upsert:
                return types.SimpleNamespace(modified_count=0)
            row = dict(plain)
            row.update(update.get("$setOnInsert") or {})
            self.rows.append(row)
        elif guard and guard[1] in (row.get(guard[0]) or []):
            return types.SimpleNamespace(modified_count=0)
        for path, v in (update.get("$set") or {}).items():
            d, k = _dig(row, path, True)
            d[k] = v
        for path, v in (update.get("$min") or {}).items():
            d, k = _dig(row, path, True)
            d[k] = min(d.get(k, v), v)
        for path, v in (update.get("$inc") or {}).items():
            d, k = _dig(row, path, True)
            d[k] = d.get(k, 0) + v
        for op in ("$push", "$addToSet"):
            for path, v in (update.get(op) or {}).items():
                d, k = _dig(row, path, True)
                d.setdefault(k, []).append(v)
        return types.SimpleNamespace(modified_count=1)


QH5_FEN = "r1bq1knr/ppppb1pp/2n5/8/2BpP3/8/PPP2PPP/RNBQK2R w KQ - 2 7"


def _student(extra_games=()):
    """Two repeated decisions in one opening: Ng5 (three games) and Qh5 (two)."""
    games = [_game(i, "Scotch Game 3...exd4", days_ago=i + 10, pgn=SCOTCH_PGN) for i in range(1, 7)]
    games += list(extra_games)
    one = _habit([{"game_id": f"g{i}", "move_number": 4, "fen": SCOTCH_FEN} for i in (1, 2, 3)])
    two = {**_habit([{"game_id": f"g{i}", "move_number": 7, "fen": QH5_FEN} for i in (4, 5)],
                    san="Qh5", better="O-O", fen=QH5_FEN), "idea": "Qh5"}
    db = _DB(games=games, coach_files=[{"user_id": "u1", "openings": [one, two]}])
    db.user_opening_mastery = _Writable()
    db.opening_practice_sessions = _Writable()
    db.game_analyses = _Coll()
    db.opening_feedback = _Coll()
    return db


def _run(coro):
    return asyncio.run(coro)


def _routes(db):
    from routes import openings as ro
    ro.set_db(db)
    return ro


def _rec(db):
    return _run(oc.build_opening_coach(db, "u1"))["recommendation"]


def _finish_lesson(db, key=KEY):
    ro = _routes(db)
    return _run(ro.update_opening_progress("scotch-game", ro.ProgressUpdateRequest(objective=key), USER))


def _start(db, key=KEY, colour="white"):
    ro = _routes(db)
    return _run(ro.start_practice_session("scotch-game", player_color=colour, objective=key, user=USER))


def _move(db, session, move):
    ro = _routes(db)
    return _run(ro.make_practice_move(
        ro.PracticeMoveRequest(session_id=session["session_id"], move=move), USER))


# ── the chain ───────────────────────────────────────────────────────────────

def test_finishing_the_lesson_changes_the_next_step():
    db = _student()
    before = _rec(db)
    assert before["status"] == "new" and before["cta"]["label"] == "Start the session"
    assert _finish_lesson(db)["objective_recorded"] is True
    after = _rec(db)
    assert after["objective"]["key"] == KEY
    assert after["status"] == "studied" and after["cta"]["label"] == "Practise it"
    assert "practice=1" in after["cta"]["href"]


def test_the_answer_is_not_drawn_once_the_student_must_find_it():
    db = _student()
    new = _rec(db)["board"]
    assert new["answer_hidden"] is False and new["better_line_san"] == ["Bc4"]
    _finish_lesson(db)
    rec = _rec(db)
    assert rec["board"]["answer_hidden"] is True and rec["board"]["better_line_san"] == []
    assert [a["kind"] for a in rec["board"]["arrows"]] == ["played"]
    assert "brings out" not in rec["objective"]["why"]
    _assert_plain(rec["objective"]["why"])


def _hours_pass(db, hours=3):
    for ev in db.user_opening_mastery.rows[0]["objective_evidence"].values():
        for field, value in list(ev.items()):
            if field.startswith("last_") or field == "first_at":
                ev[field] = value - timedelta(hours=hours)


def test_finding_it_minutes_after_being_shown_is_not_alone():
    db = _student()
    _finish_lesson(db)
    out = _move(db, _start(db), "f1c4")
    assert out["complete"] and out["evidence_status"] == "assisted_practice"
    assert "a short while ago" in out["message"]
    assert _rec(db)["status"] == "practised_assisted"
    _hours_pass(db)
    out = _move(db, _start(db), "f1c4")
    assert out["evidence_status"] == "independent_practice"
    assert _rec(db)["objective"]["key"] != KEY


def test_a_lesson_on_one_decision_says_nothing_about_another():
    db = _student()
    _finish_lesson(db)
    learning = _run(oc.build_opening_coach(db, "u1"))["learning"]
    assert [i["objective_key"] for i in learning["objectives"]] == [KEY]


def test_practice_starts_on_the_students_own_position():
    db = _student()
    session = _start(db)
    assert session["fen"] == SCOTCH_FEN and session["objective_key"] == KEY
    assert "Bc4" not in json.dumps(session)  # the answer is never sent


def test_a_wrong_answer_is_remembered_and_finding_it_after_is_with_help():
    db = _student()
    session = _start(db)
    out = _move(db, session, "f3g5")
    assert out["correct"] is False
    rec = _rec(db)
    assert rec["status"] == "in_progress" and rec["cta"]["label"] == "Try it again"
    out = _move(db, session, "f1c4")
    assert out["complete"] and out["evidence_status"] == "assisted_practice"
    assert _rec(db)["status"] == "practised_assisted"


def test_finding_it_alone_moves_the_coach_to_the_next_difficulty():
    db = _student()
    out = _move(db, _start(db), "f1c4")
    assert out["complete"] and out["evidence_status"] == "independent_practice"
    rec = _rec(db)
    assert rec["objective"]["key"] == "opening:white:e4 Nf3:Qh5"
    assert rec["because"]
    _assert_plain(rec["because"])


def test_a_hint_means_it_was_not_alone():
    db = _student()
    session = _start(db)
    _run(_routes(db).get_practice_hint(session["session_id"], USER))
    _move(db, session, "f1c4")
    assert _rec(db)["status"] == "practised_assisted"


def test_a_forged_or_wrong_side_key_falls_back_to_the_normal_line():
    db = _student()
    for key, colour in (("opening:white:e4 Nf3:Qa8", "white"), (KEY, "black")):
        session = _start(db, key, colour)
        assert "objective_key" not in session and session["fen"] != SCOTCH_FEN
    ro = _routes(db)
    out = _run(ro.update_opening_progress(
        "scotch-game", ro.ProgressUpdateRequest(objective="opening:white:x:y"), USER))
    assert out["objective_recorded"] is False


def test_reciting_the_main_line_does_not_settle_a_decision_outside_it():
    db = _student()
    db.user_opening_mastery.rows.append(
        {"user_id": "u1", "opening_key": "scotch_game", "white_independent_practice_completions": 1,
         "last_practice_evidence": {"player_color": "white", "status": "independent_practice",
                                    "completion_kind": "authored_line", "recorded_at": NOW}})
    # Qh5 -> O-O on move 7 is nowhere in the Scotch main line.
    queue = [o["key"] for o, _ in oc._queue(*(lambda c: (c["objectives"], c["learning"]))(
        _run(oc._gather(db, "u1"))))]
    assert "opening:white:e4 Nf3:Qh5" in queue


def test_a_decision_that_only_follows_the_mistake_is_not_taught():
    # Measured on a real account: the next objective sat eight moves down the
    # very line the first lesson had just taught the student out of.
    db = _student()
    line = SCOTCH_PGN.replace("4. Ng5 *", "4. Ng5 Be7 5. Nxf7 Kxf7 6. Bc4+ Kf8 7. Qh5 *")
    for g in db.games.rows:
        if g["game_id"] == "g4":
            g["pgn"] = line
    _move(db, _start(db), "f1c4")
    rec = _rec(db)
    assert rec["objective"]["key"] not in (KEY, "opening:white:e4 Nf3:Qh5")
    assert rec["objective"]["kind"] == "plans"
    # Practising one decision is not practising the opening's plans.
    assert rec["status"] == "new" and rec["opening"]["name"] == "Scotch Game"
    out = _run(oc.build_opening_coach(db, "u1"))
    assert "No early move" not in json.dumps(out)  # worked on is not fixed
    for text in (out["assessment"]["headline"], *out["assessment"]["body"]):
        _assert_plain(text, ["Scotch Game"])


# ── new games ───────────────────────────────────────────────────────────────

def _after(db, pgn, gid=90, hours=1, analysis=None):
    g = _game(gid, "Scotch Game", pgn=pgn)
    g["played_at_utc"] = ol.datetime.now(ol.timezone.utc) + timedelta(hours=hours)
    db.games.rows.append(g)
    if analysis is not None:
        db.game_analyses.rows.append({"game_id": f"g{gid}", "stockfish_analysis": {"move_evaluations": [
            {"fen_before": SCOTCH_FEN, "move": "Nxd4", "best_move": "Bc4", "cp_loss": analysis,
             "is_opponent_move": False}]}})


def test_a_new_game_with_the_same_choice_brings_it_back():
    db = _student()
    _move(db, _start(db), "f1c4")
    _after(db, SCOTCH_PGN)
    out = _run(oc.build_opening_coach(db, "u1"))
    assert out["recommendation"]["objective"]["key"] == KEY
    assert out["recommendation"]["status"] == "still_recurring"
    assert "same_decision_again" in [d["event"] for d in out["recent_developments"]]
    assert out["learning"]["summary"]["still_happening"] == 1


def test_a_new_game_with_the_good_choice_is_noticed_and_not_retaught():
    db = _student()
    _finish_lesson(db)
    _after(db, GOOD_PGN)
    out = _run(oc.build_opening_coach(db, "u1"))
    assert out["recommendation"]["objective"]["key"] != KEY
    assert "chose_better" in [d["event"] for d in out["recent_developments"]]
    assert out["learning"]["summary"]["used_in_games"] == 1
    assert "improv" not in json.dumps(out).lower()


def test_games_before_the_lesson_never_count_as_applying_it():
    db = _student([_game(50, "Scotch Game", days_ago=9, pgn=GOOD_PGN)])
    _finish_lesson(db)
    out = _run(ol.opening_learning(db, "u1"))
    assert out["objectives"][0]["new_games"]["came_up"] == 0
    assert out["objectives"][0]["status"] == "studied"


@pytest.mark.parametrize("cp,event", [(5, "chose_better"), (90, "other_move"), (None, "other_move")])
def test_a_third_move_is_only_good_when_our_analysis_says_so(cp, event):
    db = _student()
    _finish_lesson(db)
    _after(db, OTHER_PGN, analysis=cp)
    out = _run(ol.opening_learning(db, "u1"))
    assert out["objectives"][0]["latest_game"]["event"] == event
    assert out["objectives"][0]["status"] == ("applied_in_game" if cp == 5 else "studied")


def test_work_after_the_relapse_counts_and_work_before_it_does_not():
    db = _student()
    _move(db, _start(db), "f1c4")
    key = {"key": KEY, "first_at": NOW, "last_at": NOW, "last_independent": NOW}
    bad = {"when": NOW + timedelta(days=1), "event": "same_decision_again"}
    good = {"when": NOW + timedelta(days=2), "event": "chose_better"}
    assert ol.state_of(key, []) == "practised_independently"
    assert ol.state_of(key, [bad]) == "still_recurring"
    assert ol.state_of(key, [bad, good]) == "applied_in_game"
    later = {**key, "last_at": NOW + timedelta(days=3), "last_studied": NOW + timedelta(days=3)}
    assert ol.state_of(later, [bad]) == "studied"


# ── never the same introduction for ever ────────────────────────────────────

def _plain_student():
    games = [_game(i, "Italian Game", days_ago=i) for i in range(1, 8)]
    games += [_game(i, "Scotch Game", days_ago=i) for i in range(20, 25)]
    db = _DB(games=games)
    db.user_opening_mastery = _Writable()
    db.opening_practice_sessions = _Writable()
    db.game_analyses = _Coll()
    return db


def test_the_introduction_is_never_recommended_for_ever():
    db = _plain_student()
    ro = _routes(db)
    seen = []
    for _ in range(8):
        rec = _rec(db)
        seen.append(rec["objective"]["key"])
        if rec["objective"]["kind"] == "play":
            break
        _run(ro.update_opening_progress(rec["opening"]["lesson_key"],
                                        ro.ProgressUpdateRequest(), USER))
    assert len(set(seen)) == 3  # Italian plans, Scotch plans, then a real game
    assert max(seen.count(k) for k in seen) <= oc.PLAN_VIEWS
    assert seen[-1].endswith(":play")


def test_failing_it_again_and_again_lets_something_else_in():
    db = _student()
    for _ in range(2):
        session = _start(db)
        _move(db, session, "f3g5")
        _move(db, session, "f1c4")
    assert _rec(db)["objective"]["key"] == "opening:white:e4 Nf3:Qh5"


def test_every_sentence_is_plain_and_the_page_stays_serialisable():
    db = _student()
    _move(db, _start(db), "f1c4")
    _after(db, SCOTCH_PGN)
    out = _run(oc.build_opening_coach(db, "u1"))
    json.dumps(out)
    json.dumps(_run(oc.opening_hook(db, "u1")))
    for text in ol.STATUS_TEXT.values():
        _assert_plain(text)
    for d in out["recent_developments"]:
        _assert_plain(d["text"], ["Scotch Game"])


# ── different students, different teaching ───────────────────────────────────

QUEEN_OUT = "rnbqkbnr/pppp1ppp/8/4p2Q/4P3/8/PPPP1PPP/RNB1KBNR b KQkq - 1 2"


@pytest.mark.parametrize("fen,played,better,title", [
    (SCOTCH_FEN, "Ng5", "Bc4", "Bring out a new piece first"),
    (QH5_FEN, "Qh5", "O-O", "Castle first, then bring the queen"),
    (QUEEN_OUT, "g6", "Nc6", "Look at what is under attack"),
])
def test_the_teaching_follows_the_students_own_mistake(fen, played, better, title):
    point = oc.teaching_point(fen, played, better)
    assert point["title"] == title
    _assert_plain(point["title"])
    _assert_plain(point["why"])


def test_the_lesson_never_calls_the_students_move_theirs():
    assert oc.authored_idea_at("kings_pawn_opening", QUEEN_OUT, "Nc6") is None or \
        "they" not in oc.authored_idea_at("kings_pawn_opening", QUEEN_OUT, "Nc6").lower()
    fen = "rnbqkbnr/pppp1ppp/8/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R b KQkq - 1 2"
    text = oc._objective_text({"player_color": "black", "games": 4, "fen": fen,
                               "played_san": "f6", "better_san": "Nc6"}, "King's Pawn Opening",
                              oc.authored_idea_at("kings_pawn_opening", fen, "Nc6"))
    assert text["title"] == "Bring out a piece, not a pawn"


def test_a_point_is_only_made_when_the_board_shows_it():
    # e5 is attacked by the queen and unguarded; a6 leaves it, Nc6 guards it.
    assert "under attack" in oc.teaching_point(QUEEN_OUT, "a6", "Nc6")["why"]
    # Qe7 also guards it, so nothing may be said about a piece left hanging.
    assert "under attack" not in oc.teaching_point(QUEEN_OUT, "Qe7", "Nc6")["why"]
    assert oc.teaching_point(QUEEN_OUT, "Qxh5", "Nc6") is None
    assert oc.teaching_point(chess.STARTING_FEN, "e4", "e4") is None


def test_the_learning_route_is_declared_before_the_opening_key_route():
    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "routes", "openings.py"), encoding="utf-8").read()
    assert src.index('"/openings/learning"') < src.index('"/openings/{opening_key}"')


# ── a sound move is never called wrong (Mohit, 2026-12-09) ──────────────────
#
# With the personal-coach flag off the engine was never asked, and with it on
# an engine that could not answer counted against the student. Either way a
# good move came back "wrong" and was stored as a miss.

ON_OFF = pytest.mark.parametrize("flag", ["true", "false"])


def _judge(monkeypatch, flag, cp):
    from services import opening_practice_evidence as pe

    async def engine(board, move, depth=18):
        return None if cp is None else {"cp_loss": cp, "best_move_san": "Bc4", "reply_line": ["d6"]}
    monkeypatch.setenv("PERSONALIZED_OPENING_COACH_V1_ENABLED", flag)
    monkeypatch.setattr(pe, "evaluate_practice_alternative", engine)
    pe._VERDICTS.clear()
    return pe


def _missed(db):
    rows = db.user_opening_mastery.rows
    evs = [e for r in rows for e in (r.get("objective_evidence") or {}).values()]
    return sum(int(e.get("missed") or 0) for e in evs)


@ON_OFF
@pytest.mark.parametrize("cp", [0, 20, 21, 80, None])
def test_a_move_we_cannot_fault_is_never_wrong(monkeypatch, flag, cp):
    _judge(monkeypatch, flag, cp)
    db = _student()
    session = _start(db)
    out = _move(db, session, "c2c3")
    assert out.get("also_good") or out.get("move_quality") == "sound_alternative"
    assert "Wrong" not in json.dumps(out) and "before moving again" not in json.dumps(out).lower()
    assert _missed(db) == 0
    assert not db.opening_practice_sessions.rows[0].get("mistakes_made")
    if out.get("also_good"):
        _assert_plain(out["feedback"]["message"])
        # It is not the answer either: the student still has to find it.
        assert _move(db, session, "f1c4")["complete"] is True


@ON_OFF
def test_a_move_the_engine_shows_is_costly_is_still_wrong(monkeypatch, flag):
    _judge(monkeypatch, flag, 300)
    db = _student()
    out = _move(db, _start(db), "d1d4")
    assert out["correct"] is False and not out.get("also_good") and out["try_again"] is True
    assert _missed(db) == 1


@ON_OFF
def test_the_students_own_measured_mistake_is_wrong_even_with_no_engine(monkeypatch, flag):
    _judge(monkeypatch, flag, None)
    db = _student()
    out = _move(db, _start(db), "f3g5")
    assert out["correct"] is False and not out.get("also_good")
    assert _missed(db) == 1


@ON_OFF
@pytest.mark.parametrize("cp,move,known,verdict", [
    (None, "f1c4", None, "found"), (5, "c2c3", None, "also_good"), (60, "c2c3", None, "also_good"),
    (None, "c2c3", None, "also_good"), (400, "c2c3", None, "wrong"),
    (None, "f3g5", "Ng5", "wrong"), (None, "c2c3", "Ng5", "also_good"),
])
def test_the_lesson_judges_a_try_before_calling_it_wrong(monkeypatch, flag, cp, move, known, verdict):
    _judge(monkeypatch, flag, cp)
    ro = _routes(_student())
    out = _run(ro.judge_lesson_try(ro.LessonTryRequest(
        fen=SCOTCH_FEN, move=move, expected="Bc4", known_wrong=known), USER))
    assert out["verdict"] == verdict
    if out["message"]:
        _assert_plain(out["message"])


def test_the_lesson_only_judges_a_legal_move():
    ro = _routes(_student())
    for fen, move in ((SCOTCH_FEN, "a1a8"), ("nonsense", "e2e4"), (SCOTCH_FEN, "zz")):
        with pytest.raises(ro.HTTPException) as err:
            _run(ro.judge_lesson_try(ro.LessonTryRequest(fen=fen, move=move, expected="Bc4"), USER))
        assert err.value.status_code == 400


def test_the_chapter_names_the_one_move_already_measured_as_costly():
    from services.opening_lesson_plan import build_lesson_plan
    plan = _run(build_lesson_plan(_student(), "u1", "scotch-game", player_color="white", objective=KEY))
    ask = plan["chapters"][0]["play"][-1]
    assert ask["move"] == "Bc4" and ask["known_wrong"] == "Ng5"
    assert "brings out" not in plan["chapters"][0]["coach_intro"]  # it asks for that very move
