"""The personal opening coach (T1): claims it must and must not make.

Each test pins one rule from the brief's section 3 or a defect measured on
real accounts on 2026-12-09.
"""
import asyncio
import json
import os
import sys
from datetime import datetime, timedelta, timezone

import chess
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services import opening_coach as oc  # noqa: E402


# ── a tiny in-memory stand-in for the motor collections this reads ──────────

class _Cursor:
    def __init__(self, rows):
        self.rows = list(rows)

    def sort(self, field, direction):
        def key(r):
            v = r.get(field)
            return (v is not None, v if v is not None else datetime.min.replace(tzinfo=timezone.utc))
        self.rows.sort(key=key, reverse=direction < 0)
        return self

    def limit(self, n):
        self.rows = self.rows[:n]
        return self

    async def to_list(self, n):
        return self.rows[:n] if n else self.rows

    def __aiter__(self):
        self._it = iter(self.rows)
        return self

    async def __anext__(self):
        try:
            return next(self._it)
        except StopIteration:
            raise StopAsyncIteration


def _match(row, query):
    for k, v in query.items():
        if isinstance(v, dict):
            if "$in" in v and row.get(k) not in v["$in"]:
                return False
            if "$ne" in v and row.get(k) == v["$ne"]:
                return False
        elif row.get(k) != v:
            return False
    return True


class _Coll:
    def __init__(self, rows=()):
        self.rows = [dict(r) for r in rows]

    def find(self, query, projection=None):
        return _Cursor(dict(r) for r in self.rows if _match(r, query))

    async def find_one(self, query, projection=None):
        for r in self.rows:
            if _match(r, query):
                return dict(r)
        return None


class _DB:
    def __init__(self, games=(), coach_files=(), mastery=()):
        self.games = _Coll(games)
        self.player_coach_files = _Coll(coach_files)
        self.user_opening_mastery = _Coll(mastery)


NOW = datetime(2026, 12, 9, tzinfo=timezone.utc)


def _game(i, opening, colour="white", days_ago=None, platform="chess.com", pgn=None):
    return {"user_id": "u1", "game_id": f"g{i}", "opening": opening, "user_color": colour,
            "platform": platform, "pgn": pgn,
            "played_at_utc": NOW - timedelta(days=days_ago if days_ago is not None else i)}


# After 1.e4 e5 2.Nf3 Nc6 3.d4 exd4 -- white to play move 4.
SCOTCH_FEN = "r1bqkbnr/pppp1ppp/2n5/8/3pP3/5N2/PPP2PPP/RNBQKB1R w KQkq - 0 4"


def _habit(instances, san="Ng5", better="Bc4", fen=SCOTCH_FEN):
    return {"side": "white", "line": "e4 Nf3", "idea": "Ng5", "san": san, "fen": fen,
            "better_san": better, "game_id": instances[0]["game_id"],
            "review_url": f"/game/{instances[0]['game_id']}?move=4",
            "measured": {"games": len(instances), "positions": len({i['fen'] for i in instances}),
                         "game_ids": [i["game_id"] for i in instances], "instances": instances}}


# ── naming and grouping ─────────────────────────────────────────────────────

@pytest.mark.parametrize("name", [None, "", "Undefined", "unknown", "?", "From Position - None"])
def test_internal_labels_are_never_a_family(name):
    assert oc.is_unnamed(name)
    assert oc.family_of(name) is None


def test_variations_of_one_opening_are_one_family():
    a = oc.family_of("Philidor Defense 3.Bc4")
    b = oc.family_of("Philidor Defense")
    assert a and b and a["family_key"] == b["family_key"]


def test_a_game_counts_once_and_unnamed_games_are_counted_not_shown():
    games = [_game(1, "Scotch Game"), _game(2, "Scotch Game 3...exd4"),
             _game(2, "Scotch Game 3...exd4"),  # the same game twice
             _game(3, "Undefined")]
    grouped = oc.group_games(games)
    fams = grouped["families"]
    assert len(fams) == 1
    (fam,) = fams.values()
    assert len(fam["game_ids"]) == 2
    assert grouped["unnamed_games"] == 1


def test_familiarity_is_a_count_not_a_verdict():
    assert [oc.familiarity(n) for n in (1, 3, 4, 9, 10)] == [
        "rare", "rare", "occasional", "occasional", "regular"]


# ── objectives ──────────────────────────────────────────────────────────────

def test_one_game_is_never_an_objective():
    habit = _habit([{"game_id": "g1", "move_number": 4, "fen": SCOTCH_FEN}])
    assert oc.habit_objective(habit) is None


def test_only_the_same_position_counts_as_again():
    # Measured 2026-12-09: a habit grouped a move-5 opening position with a
    # move-9 middlegame because their better moves shared squares.
    other = "rnb1k1nr/pp2q1bp/4p1p1/3p1p2/3P1B2/2NB1N2/PPP1QPPP/R3K2R w KQkq - 2 9"
    habit = _habit([{"game_id": "g1", "move_number": 4, "fen": SCOTCH_FEN},
                    {"game_id": "g2", "move_number": 9, "fen": other}])
    assert oc.habit_objective(habit) is None
    habit = _habit([{"game_id": "g1", "move_number": 4, "fen": SCOTCH_FEN},
                    {"game_id": "g2", "move_number": 9, "fen": other},
                    {"game_id": "g3", "move_number": 4, "fen": SCOTCH_FEN}])
    obj = oc.habit_objective(habit)
    assert obj["games"] == 2 and obj["game_ids"] == ["g1", "g3"]


def test_an_illegal_move_is_never_drawn():
    habit = _habit([{"game_id": "g1", "move_number": 4, "fen": SCOTCH_FEN},
                    {"game_id": "g2", "move_number": 4, "fen": SCOTCH_FEN}], better="Qxh7")
    assert oc.habit_objective(habit) is None


def test_the_lesson_idea_must_be_for_this_position():
    # Bc4 is taught in the Italian, but from the start position it is not
    # even legal; the idea must not be borrowed.
    assert oc.authored_idea_at("italian-game", chess.STARTING_FEN, "Bc4") is None


def test_status_never_claims_improvement():
    studied = {"lesson_views": 1, "assisted": 0, "independent": 1,
               "last_studied": NOW - timedelta(days=5), "last_practised": NOW - timedelta(days=4)}
    assert oc.recommendation_status(studied, [NOW - timedelta(days=10)]) == "practised_independently"
    assert oc.recommendation_status(studied, [NOW - timedelta(days=1)]) == "still_recurring"
    assert oc.recommendation_status({}, []) == "new"


# ── the whole read ──────────────────────────────────────────────────────────

def _student(mastery=()):
    games = [_game(i, "Scotch Game 3...exd4") for i in range(1, 7)]
    games += [_game(10, "Undefined"), _game(11, "Caro-Kann Defense", "black"),
              _game(12, "Scotch Game", platform="coach")]
    inst = [{"game_id": f"g{i}", "move_number": 4, "fen": SCOTCH_FEN} for i in (1, 2, 3)]
    return _DB(games=games, coach_files=[{"user_id": "u1", "openings": [_habit(inst)]}],
               mastery=mastery)


def test_the_page_read_is_honest_and_serialisable():
    out = asyncio.run(oc.build_opening_coach(_student(), "u1"))
    text = json.dumps(out)  # must not raise: no datetimes leak
    lower = text.lower()
    for banned in ("you know", "don't know", "don’t know", "win rate", "undefined"):
        assert banned not in lower, banned
    assert out["schema"] == oc.SCHEMA
    assert out["assessment"]["games_read"] == 8  # the coach game is excluded
    rec = out["recommendation"]
    assert rec["objective"]["kind"] == "early_decision"
    assert len(rec["evidence"]) >= oc.MIN_GAMES_FOR_AGAIN
    assert {a["kind"] for a in rec["board"]["arrows"]} <= set(oc.ARROW_KINDS)
    assert rec["status"] == "new"
    families = out["repertoire"]["white"] + out["repertoire"]["black"]
    assert sum(f["games"] for f in families) == 7  # unnamed game not in a family
    assert "assessment" in out and "uncertainty" in out["assessment"]


def test_practising_it_alone_moves_the_coach_on():
    mastery = [{"user_id": "u1", "opening_key": "scotch-game", "lesson_views": 2,
                "last_viewed": NOW - timedelta(hours=2),
                "white_independent_practice_completions": 1,
                "last_practice_evidence": {"player_color": "white", "status": "independent",
                                           "recorded_at": NOW - timedelta(hours=1)}}]
    out = asyncio.run(oc.build_opening_coach(_student(mastery), "u1"))
    rec = out["recommendation"]
    # The Ng5 objective is put to rest; the next recommendation is different.
    assert rec is None or rec["objective"]["key"] != "opening:white:e4 Nf3:Ng5"


def test_repeating_it_after_the_lesson_is_reported_not_hidden():
    mastery = [{"user_id": "u1", "opening_key": "scotch-game", "lesson_views": 1,
                "last_viewed": NOW - timedelta(days=4, hours=12)}]
    out = asyncio.run(oc.build_opening_coach(_student(mastery), "u1"))
    assert out["recommendation"]["status"] == "still_recurring"
    events = [d["event"] for d in out["recent_developments"]]
    assert "same_decision_again" in events


def test_no_games_means_no_recommendation_and_says_so():
    out = asyncio.run(oc.build_opening_coach(_DB(), "u1"))
    assert out["recommendation"] is None
    assert out["assessment"]["games_read"] == 0
    assert out["assessment"]["uncertainty"]


def test_coach_route_is_declared_before_the_opening_key_route():
    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "routes", "openings.py"), encoding="utf-8").read()
    assert src.index('"/openings/coach"') < src.index('"/openings/{opening_key}"')


def test_the_home_hook_reports_activity_without_claiming_improvement():
    mastery = [{"user_id": "u1", "opening_key": "scotch-game", "lesson_views": 1,
                "last_viewed": NOW - timedelta(hours=3),
                "white_independent_practice_completions": 1,
                # the status value opening_mastery_tracker writes
                "last_practice_evidence": {"player_color": "white", "status": "independent_practice",
                                           "recorded_at": NOW - timedelta(hours=2)}}]
    hook = asyncio.run(oc.opening_hook(_student(mastery), "u1"))
    json.dumps(hook)
    assert hook["last_activity"]["kind"] == "practised_alone"
    assert "improv" not in json.dumps(hook).lower()
    hook = asyncio.run(oc.opening_hook(_student(), "u1"))
    assert hook["candidate"]["topic_key"] == "opening:white:e4 Nf3:Ng5"
    assert hook["last_activity"] is None


SCOTCH_PGN = '[Event "x"]\n\n1. e4 e5 2. Nf3 Nc6 3. d4 exd4 4. Ng5 *\n'


def _lesson_student():
    db = _student()
    for g in db.games.rows:
        if g["game_id"] == "g1":
            g["pgn"] = SCOTCH_PGN
    return db


def test_the_lesson_opens_on_the_students_own_position():
    from services.opening_lesson_plan import build_lesson_plan
    key = "opening:white:e4 Nf3:Ng5"
    plan = asyncio.run(build_lesson_plan(_lesson_student(), "u1", "scotch-game",
                                         player_color="white", objective=key))
    first = plan["chapters"][0]
    assert first["key"] == "your_game" and first["objective_key"] == key
    board = chess.Board()
    for step in first["play"]:
        board.push_san(step["move"])  # every move legal from the start
    assert first["play"][-1]["move"] == "Bc4"
    assert first["play"][-1]["ask"]
    assert plan["personalised"] is True


def test_a_forged_or_mismatched_objective_never_reaches_the_board():
    from services.opening_lesson_plan import build_lesson_plan
    for key, colour in (("opening:white:e4 Nf3:Qh5", "white"),
                        ("opening:white:e4 Nf3:Ng5", "black")):
        plan = asyncio.run(build_lesson_plan(_lesson_student(), "u1", "scotch-game",
                                             player_color=colour, objective=key))
        assert all(c.get("objective_key") is None for c in plan["chapters"])


def test_the_recommendation_links_the_lesson_to_the_objective():
    out = asyncio.run(oc.build_opening_coach(_lesson_student(), "u1"))
    href = out["recommendation"]["cta"]["href"]
    assert href.startswith("/openings/") and "objective=opening%3Awhite%3Ae4%20Nf3%3ANg5" in href
    assert out["recommendation"]["board"]["line_san"] == ["e4", "e5", "Nf3", "Nc6", "d4", "exd4"]


# ── where the game leaves the lesson ────────────────────────────────────────

def test_leave_point_names_who_left_the_lesson_and_where():
    index = oc.lesson_index("scotch_game")
    if not index:
        pytest.skip("scotch lesson not publishable in this checkout")
    lp = oc.leave_point(SCOTCH_PGN, index, "white")
    assert lp and lp["by"] == "student" and lp["san"] == "Ng5"
    assert lp["line_san"] == ["e4", "e5", "Nf3", "Nc6", "d4", "exd4"]
    # The same game seen from Black: the opponent is the one who left.
    lp = oc.leave_point(SCOTCH_PGN, index, "black")
    assert lp["by"] == "opponent" and lp["san"] == "Ng5"


def _walk_db(cp):
    games = [_game(i, "Scotch Game", pgn=SCOTCH_PGN) for i in (1, 2, 3)]
    rows = [{"game_id": f"g{i}", "stockfish_analysis": {"move_evaluations": [
        {"fen_before": SCOTCH_FEN, "move": "Ng5", "best_move": "Bc4", "cp_loss": cp,
         "is_opponent_move": False}]}} for i in (1, 2, 3)]
    db = _DB(games=games)
    db.game_analyses = _Coll(rows)
    return db


def test_leaving_the_lesson_is_an_objective_only_when_it_costs():
    grouped = oc.group_games(_walk_db(0).games.rows)
    if not oc.lesson_index("scotch_game"):
        pytest.skip("scotch lesson not publishable in this checkout")
    dates = {f"g{i}": NOW for i in (1, 2, 3)}
    costly = asyncio.run(oc.walked_objectives(_walk_db(300), "u1", grouped["families"], dates, 1200))
    assert len(costly) == 1 and costly[0]["kind"] == "after_book"
    assert costly[0]["played_san"] == "Ng5" and costly[0]["better_san"] == "Bc4"
    assert costly[0]["games"] == 3
    cheap = asyncio.run(oc.walked_objectives(_walk_db(10), "u1", grouped["families"], dates, 1200))
    assert cheap == []


# ── what the player reads: plain English, no numbers (Mohit, 2026-09-25) ────

import re  # noqa: E402

JARGON = ("material", "initiative", "prophylaxis", "tempo", "zwischenzug",
          "fianchetto", "outpost", "counterplay", "compensation", "theory")


def _player_strings(out):
    a = out["assessment"]
    yield from [a["headline"], *(a["body"] or [])]
    if a.get("uncertainty"):
        yield a["uncertainty"]
    rec = out.get("recommendation")
    if rec:
        yield rec["objective"]["title"]
        yield rec["objective"]["why"]
        yield rec["cta"]["label"]
    for d in out["recent_developments"]:
        yield d["text"]
    yield from out["unsupported"]


def _assert_plain(text, names=()):
    for n in names:
        text = text.replace(n, "Name")
    assert not re.search(r"\d", text), text
    assert "%" not in text, text
    for term in JARGON:
        assert term not in text.lower(), (term, text)
    for sentence in [x for x in re.split(r"[.?!:]", text) if x.strip()]:
        assert len(sentence.split()) <= 12, ("sentence too long", sentence)
    for word in re.sub(r"[^\w' -]", " ", text).split():
        assert len(word) <= 10, ("word too long", word, text)


def _names(out):
    return [f["name"] for f in out["repertoire"]["white"] + out["repertoire"]["black"]]


@pytest.mark.parametrize("make", [
    lambda: _student(),
    lambda: _lesson_student(),
    lambda: _walk_db(300),
    lambda: _DB(),
    lambda: _DB(games=[_game(i, "Italian Game") for i in range(1, 8)]),
])
def test_no_number_or_hard_word_reaches_the_player(make):
    db = make()
    if not hasattr(db, "game_analyses"):
        db.game_analyses = _Coll()
    out = asyncio.run(oc.build_opening_coach(db, "u1"))
    for text in _player_strings(out):
        _assert_plain(text, _names(out))


def test_the_lesson_chapter_from_your_games_is_plain():
    from services.opening_lesson_plan import build_lesson_plan
    db = _lesson_student()
    db.game_analyses = _Coll()
    plan = asyncio.run(build_lesson_plan(db, "u1", "scotch-game", player_color="white",
                                         objective="opening:white:e4 Nf3:Ng5"))
    chapter = plan["chapters"][0]
    _assert_plain(chapter["coach_intro"])
    for step in chapter["play"]:
        for field in ("say", "ask", "if_wrong"):
            if step.get(field):
                _assert_plain(step[field])


def test_the_watch_link_is_offered_for_the_teaching_position():
    from urllib.parse import parse_qs, urlparse
    out = asyncio.run(oc.build_opening_coach(_lesson_student(), "u1"))
    w = out["recommendation"]["practice"]["watch_with_coach"]
    assert w["available"] is None  # checked by the page, never guessed
    q = parse_qs(urlparse(w["availability_url"]).query)
    assert q["fen"] == [SCOTCH_FEN] and q["move"] == ["Bc4"] and q["color"] == ["white"]
    assert parse_qs(urlparse(w["href"]).query)["back"][0].startswith("/openings/scotch-game")
