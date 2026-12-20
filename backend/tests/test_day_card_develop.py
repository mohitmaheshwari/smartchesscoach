"""The Develop row (Milestone 1, Step 3, part D): once a week, a line worked
out without moving the pieces (/calculation-test) or the opponent's next move
(/probe). Done by his answers on the page, never by opening it."""
import asyncio
import re
import copy
import os
import sys
from datetime import date, datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services import daily_plan as dp
from services import home_three
from tests.test_living_plan import NOW, Coll, stored_day

WED = date(2026, 12, 16)            # a Wednesday; its week starts Monday 14 Dec


def done(day, kind):
    return {"day": day, "tasks": [{"id": f"develop:{kind}:x", "slot": "develop", "develop": kind,
                                   "done_at": NOW}]}


def test_a_student_with_no_develop_this_week_gets_the_row():
    row = dp.pick_develop([], WED, 1300, lead=("calculation", "games"))
    assert row["develop"] == "calculation" and row["url"] == "/calculation-test"
    assert row["id"] == "develop:calculation:2026-12-14"          # the same id all week
    assert row["ticks"] == dp.DEVELOP_TICKS and row["count"] == 3
    assert row["reason_code"] == "games"


def test_more_mistakes_under_pressure_puts_the_probe_first_whatever_the_rating():
    row = dp.pick_develop([], WED, 2065, lead=("probe", "pressure"))
    assert row["develop"] == "probe" and row["url"] == "/probe?row=CG-15-06" and row["reason_code"] == "pressure"
    assert row["text"].startswith(dp.DEVELOP_LEAD_WORDS["pressure"])


def test_games_with_no_pressure_gap_put_calculation_first_even_below_1000():
    row = dp.pick_develop([], WED, 580, lead=("calculation", "games"))
    assert row["develop"] == "calculation"


def test_the_ai_lesson_s_develop_need_leads():
    row = dp.pick_develop([], WED, 2065, lead=("probe", "lesson"))
    assert row["develop"] == "probe" and row["reason_code"] == "lesson"


def test_rating_picks_only_when_there_is_no_evidence_at_all():
    assert dp.pick_develop([], WED, 640)["develop"] == "probe"
    assert dp.pick_develop([], WED, 1300)["develop"] == "calculation"
    assert dp.pick_develop([], WED, 1300)["reason_code"] == "level"


def test_one_done_this_week_means_no_row_until_next_monday():
    assert dp.pick_develop([done("2026-12-14", "calculation")], WED, 1300) is None
    nxt = dp.pick_develop([done("2026-12-14", "calculation")], date(2026, 12, 21), 1300,
                          lead=("calculation", "games"))
    assert nxt["develop"] == "probe" and nxt["reason_code"] == "turns"   # the two take turns


def test_a_row_shown_but_not_done_last_week_does_not_count():
    shown = {"day": "2026-12-09", "tasks": [{"id": "develop:probe:2026-12-07", "slot": "develop",
                                             "develop": "probe"}]}
    assert dp.pick_develop([shown], WED, 1300, lead=("probe", "pressure"))["develop"] == "probe"


def test_a_student_still_learning_the_rules_gets_no_develop():
    assert dp.pick_develop([], WED, 400, stage="rules") is None
    assert dp.pick_develop([], WED, 400, stage="first_game") is None


def test_the_row_sits_after_the_look_back_and_before_play():
    file = {"rating": 1300}
    tasks = dp.build_tasks(file, {}, [], WED, plan={"level": 1300, "stage": None}, due={})
    slots = [t["slot"] for t in tasks]
    assert "develop" in slots and slots.index("develop") == slots.index("play") - 1
    assert list(dp.SLOT_ORDER) == ["fix", "new", "look_back", "develop", "play"]


def test_it_is_done_by_answers_never_by_opening():
    row = {**dp.pick_develop([], WED, 1300, lead=("calculation", "games")), "slot": "develop"}
    tasks = [copy.deepcopy(row)]
    assert dp.apply_proofs(tasks, {}, {}, {}, NOW, develop_today={"calculation": 2}) is False
    assert dp.apply_proofs(tasks, {}, {}, {}, NOW, develop_today={"calculation": 3}) is True
    assert tasks[0]["done_at"] == NOW
    # The probe's answers do not tick the calculation row.
    other = [copy.deepcopy(row)]
    assert dp.apply_proofs(other, {}, {}, {}, NOW, develop_today={"probe": 9}) is False
    # Opening the page is not doing it.
    coll = Coll(stored_day([copy.deepcopy(row)]))
    assert asyncio.run(dp.tick({dp.COLLECTION: coll}, "u", row["id"], "UTC", now=NOW)) is False
    assert coll.writes == []


class _Count:
    def __init__(self, rows):
        self.rows = rows
        self.queries = []

    async def count_documents(self, query):
        self.queries.append(query)
        lo, hi = query["created_at"]["$gte"], query["created_at"]["$lt"]
        return sum(1 for r in self.rows if r["user_id"] == query["user_id"] and lo <= r["created_at"] < hi
                   and not (query.get("skipped") and r.get("skipped")))


class _DB(dict):
    def __getattr__(self, name):
        return self[name]


def test_answers_are_counted_for_his_own_day_in_each_page_s_own_time_form():
    day = date(2026, 12, 15)
    calc = _Count([{"user_id": "u", "created_at": datetime(2026, 12, 15, 10, tzinfo=timezone.utc)},
                   {"user_id": "u", "created_at": datetime(2026, 12, 14, 10, tzinfo=timezone.utc)},
                   {"user_id": "v", "created_at": datetime(2026, 12, 15, 10, tzinfo=timezone.utc)}])
    probe = _Count([{"user_id": "u", "created_at": datetime(2026, 12, 15, 11, tzinfo=timezone.utc).isoformat()},
                    {"user_id": "u", "skipped": True,
                     "created_at": datetime(2026, 12, 15, 12, tzinfo=timezone.utc).isoformat()}])
    db = _DB(calculation_test_attempts=calc, diagnostic_probe_attempts=probe)
    tasks = [{"slot": "develop", "develop": "calculation"}, {"slot": "develop", "develop": "probe"}]
    out = asyncio.run(dp.develop_answers(db, "u", tasks, day, dp.zone("UTC")))
    assert out == {"calculation": 1, "probe": 1}                  # a skipped probe is not an answer
    # Nothing to read when the row is done or absent.
    assert asyncio.run(dp.develop_answers(db, "u", [{"slot": "develop", "develop": "probe", "done_at": NOW}],
                                          day, dp.zone("UTC"))) == {}


def test_my_coach_shows_develop_on_normal_when_no_look_back_is_due():
    new = {"id": "theme:pin", "slot": "new"}
    develop = {"id": "develop:probe:2026-12-14", "slot": "develop"}
    play = {"id": "play:coach", "slot": "play"}
    look = {"id": "look:theme:fork:2026-12-16", "slot": "look_back"}
    out = home_three.activities([new, develop, play], "normal", [], has_talk=False)
    assert [a["id"] for a in out] == ["theme:pin", "develop:probe:2026-12-14"]
    assert out[1]["label"] == "Develop"
    # A look back due today goes first: it loses value if it waits.
    out = home_three.activities([new, look, develop, play], "normal", [], has_talk=False)
    assert [a["id"] for a in out] == ["theme:pin", look["id"]]
    # Long shows them all.
    out = home_three.activities([new, look, develop, play], "long", [], has_talk=False)
    assert [a["id"] for a in out] == ["theme:pin", look["id"], develop["id"], "play:coach"]


# ---------------------------------------------------------------------------
# The evidence: mistakes under pressure in his own games
# ---------------------------------------------------------------------------
IN_CHECK = "4k3/8/8/8/8/8/4r3/4K3 w - - 0 1"
KNIGHT_HIT_BY_PAWN = "4k3/8/8/3p4/4N3/8/8/4K3 w - - 0 1"
ROOK_TRADE_OFFERED = "3rk3/8/8/8/8/8/8/3RK3 w - - 0 1"       # attacked by a rook, and protected
CALM = "4k3/8/8/8/8/8/8/4K2R w - - 0 1"


def test_pressure_is_check_or_a_piece_hit_by_a_cheaper_or_unprotected():
    assert dp.under_pressure(IN_CHECK) and dp.under_pressure(KNIGHT_HIT_BY_PAWN)
    assert not dp.under_pressure(ROOK_TRADE_OFFERED) and not dp.under_pressure(CALM)
    assert not dp.under_pressure("not a fen")


def _rows(p_err, p_ok, c_err, c_ok, game="g1"):
    def row(fen, cp):
        return {"game_id": game, "color": "white", "fen_before": fen, "cp_loss": cp, "execution_quality": "x"}
    return ([row(IN_CHECK, 200)] * p_err + [row(IN_CHECK, 10)] * p_ok
            + [row(CALM, 200)] * c_err + [row(CALM, 10)] * c_ok)


GAMES = [{"game_id": "g1", "platform": "lichess", "user_color": "white"}]


def test_the_gap_must_be_real_and_each_side_needs_enough_moves():
    assert dp.pressure_counts(GAMES, _rows(15, 45, 6, 94)) == (15, 60, 6, 100)
    assert dp.pressure_gap(15, 60, 6, 100)                       # 25% vs 6%
    assert not dp.pressure_gap(8, 60, 10, 100)                   # 13% vs 10%: no gap
    assert not dp.pressure_gap(10, 20, 6, 100)                   # too few attacked moves


def test_ungraded_moves_the_opponent_s_moves_and_coach_games_are_not_counted():
    rows = _rows(1, 0, 0, 0) + [{"game_id": "g1", "color": "white", "fen_before": IN_CHECK, "cp_loss": 0},
                                {"game_id": "g1", "color": "black", "fen_before": IN_CHECK, "cp_loss": 300,
                                 "execution_quality": "x"},
                                {"game_id": "c1", "color": "white", "fen_before": IN_CHECK, "cp_loss": 300,
                                 "execution_quality": "x"}]
    games = GAMES + [{"game_id": "c1", "platform": "coach", "user_color": "white"}]
    assert dp.pressure_counts(games, rows) == (1, 1, 0, 0)


class _Cursor:
    def __init__(self, rows):
        self.rows = rows

    def sort(self, *a, **k):
        return self

    def limit(self, n):
        self.rows = self.rows[:n]
        return self

    async def to_list(self, length=None):
        return list(self.rows)


class _Find:
    def __init__(self, rows):
        self.rows = rows

    def find(self, query, projection=None):
        ids = (query.get("game_id") or {}).get("$in")
        return _Cursor([r for r in self.rows if ids is None or r.get("game_id") in ids])


def _games_db(rows, games=None):
    games = GAMES if games is None else games
    return _DB(games=_Find([{**g, "user_id": "u", "is_analyzed": True} for g in games]),
               move_observations=_Find(rows))


def test_his_games_decide_probe_or_calculation_and_no_game_means_no_evidence():
    assert asyncio.run(dp.develop_lead_from_games(_games_db(_rows(15, 45, 6, 94)), "u")) == ("probe", "pressure")
    assert asyncio.run(dp.develop_lead_from_games(_games_db(_rows(8, 52, 10, 90)), "u")) == ("calculation", "games")
    assert asyncio.run(dp.develop_lead_from_games(_games_db([], games=[]), "u")) is None


def test_the_lesson_s_develop_need_beats_his_games(monkeypatch):
    async def games_say(db, uid):
        return "calculation", "games"
    monkeypatch.setattr(dp, "develop_lead_from_games", games_say)
    assert asyncio.run(dp.develop_lead(None, "u", {"develop_need": "probe"})) == ("probe", "lesson")
    assert asyncio.run(dp.develop_lead(None, "u", {"develop_need": "nonsense"})) == ("calculation", "games")
    assert asyncio.run(dp.develop_lead(None, "u", None)) == ("calculation", "games")


def test_the_plan_s_lead_reaches_the_row():
    plan = {"level": 2065, "stage": None, "develop_lead": ("probe", "pressure")}
    tasks = dp.build_tasks({"rating": 2065}, {}, [], WED, plan=plan, due={})
    assert next(t for t in tasks if t["slot"] == "develop")["develop"] == "probe"


def test_the_probe_rows_title_matches_the_questions_it_opens():
    """S11's day 3: "What will they play?" opened /probe, which serves the row
    it knows least about, and 1 of 5 questions asked for the opponent's move.
    The row's url names a bank row whose every question is that kind, and
    the row holds enough of them for its count."""
    from urllib.parse import parse_qs, urlparse
    from services.detector_probe import load_item_bank
    from routes.diagnostic import next_probe_item
    import inspect

    assert "row_id" in inspect.signature(next_probe_item).parameters   # the server filters by it
    bank = load_item_bank()
    for kind, task in dp.DEVELOP_TASKS.items():
        spec = dp.DEVELOP_KINDS[kind]
        row = parse_qs(urlparse(spec["url"]).query)["row"][0]
        items = [i for i in bank.values() if row in i.row_ids]
        assert len(items) >= spec["count"]
        assert {i.task for i in items} == {task}, (kind, sorted({i.task for i in items}))
    probe = dp.DEVELOP_KINDS["probe"]
    assert "opponent will play" in probe["text"] and "choose your own move" not in probe["text"]


# Mohit: no numbers in student text, as digits or as words. "This one" and
# "one of your games" are not counts; "One position" is.
NUMBER_WORDS = re.compile(
    r"\d|\b(?:two|three|four|five|six|seven|eight|nine|ten|twice|dozen)\b"
    r"|\bone\s+(?:new\s+)?(?:position|puzzle|game|move|lesson)s?\b(?!\s+at a time)", re.I)


def _row_words(path):
    """Every piece of English the module writes into a row's "title" or
    "text": the literal parts of each value, and the strings held by any name
    the value uses (in its function, or at module level). A filled-in part,
    such as a clock name or an idea's title, comes from data and is not here."""
    import ast
    tree = ast.parse(open(path, encoding="utf-8").read())
    parent, assigns = {}, {}
    for n in ast.walk(tree):
        for c in ast.iter_child_nodes(n):
            parent[id(c)] = n

    def scope_of(n):
        while id(n) in parent:
            n = parent[id(n)]
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                return n
        return tree

    for n in ast.walk(tree):
        if isinstance(n, ast.Assign):
            for t in n.targets:
                if isinstance(t, ast.Name):
                    assigns.setdefault((id(scope_of(n)), t.id), []).append(n.value)

    # A link is not student text. Following a name such as `spec` reaches the
    # whole dict it came from, urls included, and a url may carry a row id with
    # digits in it (DEVELOP_PROBE_ROW = "CG-15-06"). Nobody reads a url aloud,
    # so its strings are left out. Only "url" values: everything else a
    # followed name reaches is still read.
    in_a_url = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Dict):
            for k, v in zip(n.keys, n.values):
                if isinstance(k, ast.Constant) and k.value == "url":
                    in_a_url.update(id(x) for x in ast.walk(v))

    def words(node, scope, seen):
        for n in ast.walk(node):
            if id(n) in in_a_url:
                continue
            if isinstance(n, ast.Constant) and isinstance(n.value, str):
                yield n.lineno, n.value
            elif isinstance(n, ast.Name) and n.id not in seen:
                for sc in (scope, tree):
                    for v in assigns.get((id(sc), n.id), []):
                        yield from words(v, sc, seen | {n.id})

    for d in ast.walk(tree):
        if isinstance(d, ast.Dict):
            for k, v in zip(d.keys, d.values):
                if isinstance(k, ast.Constant) and k.value in ("title", "text"):
                    yield from words(v, scope_of(d), frozenset())


def test_no_day_card_row_says_a_number():
    found = [(line, s) for line, s in _row_words(dp.__file__) if NUMBER_WORDS.search(s)]
    assert not found, found


def test_the_row_check_sees_the_rows():
    words = {s for _, s in _row_words(dp.__file__)}
    assert dp.DEVELOP_KINDS["probe"]["text"] in words and dp.APPLY_TEXT in words
    assert "A few games at " in words and "A few positions from real games" in words
    assert NUMBER_WORDS.search("Five positions.") and NUMBER_WORDS.search("Two games at ")
    assert NUMBER_WORDS.search("One puzzle to show it stuck.")
    assert not NUMBER_WORDS.search("This one slipped. Find it in one of your games, one position at a time.")


# --------------------------------------------------------------------------
# A row never promises a visit its page cannot give (20 Dec)
# --------------------------------------------------------------------------
# "What will they play?" needs five answers. Served by rating, a 600 had two
# positions left: the row could never be ticked.
ALL_VISITS = 20          # whole visits of five a 600 has (8 until release 150 added sixty positions)


def _student(level, games=0, visits=0):
    """A student in a small database, his visits answered in the real order."""
    from services import player_coach_file as pcf
    from services import probe_serving
    from services.detector_probe import load_item_bank
    from tests.test_probe_routes import _DB as ProbeDB

    db, bank = ProbeDB(), load_item_bank()
    db[pcf.COLLECTION].rows.append({"user_id": "u", "rating": level})
    db.games.rows.extend({"user_id": "u", "is_analyzed": True, "game_id": f"g{n}"} for n in range(games))
    for n in range(visits * 5):
        _answer_next(db, bank, level, n)
    return db, bank


def _answer_next(db, bank, level, n):
    from services import probe_serving

    rows = db.diagnostic_probe_attempts.rows
    item = probe_serving.servable(bank, rows, dp.DEVELOP_PROBE_ROW, level)[0]
    rows.append({"user_id": "u", "item_id": item.item_id, "row_ids": list(item.row_ids),
                 "created_at": f"2026-12-{1 + n // 24:02d}T{n % 24:02d}"})


def _left(db, bank):
    from services import probe_serving
    rows, count = list(db.diagnostic_probe_attempts.rows), 0
    while True:
        nxt = probe_serving.servable(bank, rows, dp.DEVELOP_PROBE_ROW, 600)
        if not nxt:
            return rows[len(db.diagnostic_probe_attempts.rows):]
        count += 1
        rows.append({"user_id": "u", "item_id": nxt[0].item_id, "row_ids": list(nxt[0].row_ids),
                     "created_at": f"2027-01-{1 + count // 24:02d}T{count % 24:02d}"})


def _row(db, level, shown=(), lead=None):
    closed = asyncio.run(dp.develop_closed(db, "u", shown))
    return dp.pick_develop([], WED, level, lead=lead, closed=closed)


def test_a_600_with_no_games_gets_the_probe_and_after_his_last_visit_no_row():
    db, _ = _student(600)
    assert _row(db, 600)["develop"] == "probe"
    db, _ = _student(600, visits=ALL_VISITS - 1)
    assert _row(db, 600)["develop"] == "probe"       # the last visit is whole
    db, _ = _student(600, visits=ALL_VISITS)
    assert _row(db, 600) is None                     # no games, nothing left: no row, never an empty page


def test_a_600_after_his_last_visit_works_out_lines_from_his_games():
    db, _ = _student(600, games=3, visits=ALL_VISITS)
    assert _row(db, 600)["develop"] == "calculation"
    assert _row(db, 600, lead=("probe", "pressure"))["develop"] == "calculation"


def test_a_1400_with_games_keeps_what_his_games_say():
    db, _ = _student(1400, games=3)
    assert asyncio.run(dp.develop_closed(db, "u")) == frozenset()
    assert _row(db, 1400, lead=("calculation", "games"))["develop"] == "calculation"
    assert _row(db, 1400, lead=("probe", "pressure"))["develop"] == "probe"


def test_a_1400_with_no_games_is_not_sent_to_lines_from_his_own_games():
    db, _ = _student(1400)
    assert _row(db, 1400)["develop"] == "probe"


def test_a_row_already_on_todays_card_does_not_change_after_three_answers():
    db, bank = _student(600, games=3, visits=ALL_VISITS - 1)
    first = ALL_VISITS * 5 - 5
    while len(_left(db, bank)) > 5:                   # exactly his last five are left
        _answer_next(db, bank, 600, first)
        first += 1
    row = _row(db, 600)
    assert row["develop"] == "probe"
    for n in range(first, first + 3):
        _answer_next(db, bank, 600, n)               # three of today's five
    assert "probe" in asyncio.run(dp.develop_closed(db, "u"))           # fewer than five are left ...
    again = _row(db, 600, shown=[{**row, "slot": "develop"}])
    assert again == row                                                  # ... and his row stays
    for n in range(first + 3, first + 5):
        _answer_next(db, bank, 600, n)               # and it can be finished


def test_the_coach_s_own_step_gives_way_when_nothing_is_left_there():
    lead = {"chosen_from": "coach_lead", "topic_key": "t", "title": "Their threats",
            "activity": {"kind": "develop", "develop": "probe", "slot": "develop"}}
    assert dp.objective_task(lead, 600, (), WED, [])["develop"] == "probe"
    assert dp.objective_task(lead, 600, (), WED, [], closed={"probe"}) is None


def test_a_failed_read_closes_nothing():
    assert asyncio.run(dp.develop_closed(object(), "u")) == frozenset()


def _card(monkeypatch, db, level, shown=(), lead=None):
    """The Develop row as the real `_picks` makes it; only the parts that have
    nothing to do with Develop are stubbed."""
    class History:
        def find(self, *a, **k):
            return self

        sort = limit = find

        async def to_list(self, n=None):
            return []

    def gives(value):
        async def stub(*a, **k):
            return value
        return stub

    db._colls[dp.COLLECTION] = History()
    monkeypatch.setattr(dp, "fix_answers", gives([]))
    monkeypatch.setattr(dp, "with_fix_lesson", gives([]))
    monkeypatch.setattr(dp, "_knowledge_and_game", gives(([], None, None)))
    monkeypatch.setattr(dp, "curriculum", gives(({"level": level, "stage": None}, {})))
    monkeypatch.setattr(dp, "lead_for_day", gives(lead))
    monkeypatch.setattr(dp, "student_repertoire", gives({}))
    tasks = asyncio.run(dp._picks(db, "u", {"rating": level}, {}, WED, NOW, shown=shown))[3]
    return next((t for t in tasks if t["slot"] == "develop"), None)


def test_the_card_itself_follows_what_is_left(monkeypatch):
    coach = {"chosen_from": "coach_lead", "topic_key": "t", "title": "Their threats",
             "activity": {"kind": "develop", "develop": "probe", "slot": "develop"}}
    fresh, _ = _student(600)
    assert _card(monkeypatch, fresh, 600)["develop"] == "probe"
    spent, _ = _student(600, visits=ALL_VISITS)
    assert _card(monkeypatch, spent, 600) is None
    assert _card(monkeypatch, spent, 600, lead=coach) is None
    games, _ = _student(600, games=3, visits=ALL_VISITS)
    assert _card(monkeypatch, games, 600, lead=coach)["develop"] == "calculation"
    # The same spent bank, but the row is on his card already: it stays.
    mine = {"id": "develop:probe:2026-12-14", "slot": "develop", "develop": "probe"}
    assert _card(monkeypatch, spent, 600, shown=[mine])["id"] == mine["id"]


def test_a_finished_row_holds_nothing_open(monkeypatch):
    """Done today, then a newer explanation asks for the probe again: with
    nothing left there, no second row onto an empty page."""
    spent, _ = _student(600, visits=ALL_VISITS)
    mine = {"id": "develop:probe:2026-12-14", "slot": "develop", "develop": "probe"}
    assert "probe" not in asyncio.run(dp.develop_closed(spent, "u", [mine]))
    assert "probe" in asyncio.run(dp.develop_closed(spent, "u", [{**mine, "done_at": NOW}]))
