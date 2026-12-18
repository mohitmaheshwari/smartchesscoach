"""The after-game clock note (9F scope, Version A: no numbers reach the student)."""
import asyncio
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services import clock_note as cn  # noqa: E402
from services import coaching_relationship as cr  # noqa: E402


def _stamp(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 3600}:{(s % 3600) // 60:02d}:{s % 60:02d}"


def make_pgn(white_clocks, black_clocks, tc="600+0", result="0-1"):
    """A legal knight shuffle with one %clk per ply."""
    moves = [("Nf3", "Nf6"), ("Ng1", "Ng8")]
    out = [f'[Result "{result}"]', f'[TimeControl "{tc}"]', ""]
    body = []
    for i, (w, b) in enumerate(zip(white_clocks, black_clocks)):
        mw, mb = moves[i % 2]
        body.append(f"{i + 1}. {mw} {{ [%clk {_stamp(w)}] }} {i + 1}... {mb} {{ [%clk {_stamp(b)}] }}")
    return "\n".join(out) + " ".join(body) + f" {result}"


def game(me_white=True, me=None, them=None, moves=40, tc="600+0", result="0-1",
         termination="resignation", gid="g1"):
    me = me or (lambda n: 600 - 10 * n)
    them = them or (lambda n: 600 - 5 * n)
    white = [me(n) if me_white else them(n) for n in range(1, moves + 1)]
    black = [them(n) if me_white else me(n) for n in range(1, moves + 1)]
    return {"game_id": gid, "user_color": "white" if me_white else "black",
            "pgn": make_pgn(white, black, tc, result), "result": result,
            "termination": termination, "played_at_utc": datetime(2026, 12, 1, tzinfo=timezone.utc)}


def test_no_digit_ever_reaches_the_student():
    for table in (cn._LINES, cn._HABIT_LINES, cn._GAP_LINES):
        for text in table.values():
            assert not re.search(r"\d|\b(one|two|three|four|five|six|seven|eight|nine|ten|twice|half|third|quarter|dozen)\b",
                                 text, re.I), text


def test_reads_both_clocks_after_blacks_move():
    r = cn.read_game(game(me=lambda n: 600 - 12 * n, them=lambda n: 600 - 4 * n))
    assert r["base"] == 600
    assert r["at"][25] == (300.0, 500.0)
    assert r["at"][35] == (180.0, 460.0)


def test_reads_the_same_as_black():
    r = cn.read_game(game(me_white=False, me=lambda n: 600 - 12 * n, them=lambda n: 600 - 4 * n))
    assert r["at"][25] == (300.0, 500.0)


def test_daily_untimed_and_clockless_games_give_nothing():
    assert cn.read_game(game(tc="1/86400")) is None
    assert cn.read_game({**game(), "pgn": game()["pgn"].replace("600+0", "-")}) is None
    assert cn.read_game({**game(), "pgn": "1. e4 e5 0-1"}) is None


def test_the_stored_time_control_is_the_fallback():
    g = game()
    g["pgn"] = g["pgn"].replace('[TimeControl "600+0"]\n', "")
    assert cn.read_game(g) is None
    g["time_control"] = "600+0"
    assert cn.read_game(g)["base"] == 600


def test_a_game_that_ends_before_the_middle_gives_no_note():
    assert cn.note_line(cn.read_game(game(moves=20))) is None


def test_not_behind_gives_no_note():
    # 30 seconds behind of 600 at move 25 is 5%, under the cut-off.
    r = cn.read_game(game(me=lambda n: 600 - 6 * n, them=lambda n: 600 - 5 * n, moves=30))
    assert cn.note_line(r) is None


def test_behind_in_the_middle():
    r = cn.read_game(game(me=lambda n: 600 - 14 * n, them=lambda n: 600 - 6 * n, moves=30))
    # 250 v 450 at move 25: 33% behind, not twice.
    assert cn.note_line(r)["key"] == "middle"


def test_twice_at_the_ending_is_told_first():
    r = cn.read_game(game(me=lambda n: 600 - 14 * n, them=lambda n: 600 - 4 * n))
    note = cn.note_line(r)
    assert note["key"] == "ending_twice" and note["move"] == 35


def test_twice_at_the_ending_is_told_even_when_the_share_is_small():
    # G-S11-03 shape: 31 seconds against 2:34 at move 35 is 20% of a 600 base.
    r = {"base": 600, "at": {25: (300, 320), 35: (31.6, 154.1)}, "score": 0, "lost_on_time": False}
    assert cn.note_line(r)["key"] == "ending_twice"
    r["at"][35] = (100, 150)
    assert cn.note_line(r) is None


def _read(at, score, lost_on_time=False, base=600):
    return {"base": base, "at": at, "score": score, "lost_on_time": lost_on_time}


def test_keep_a_third_needs_both_groups_and_a_real_gap():
    kept = [_read({30: (300, 300)}, 1.0) for _ in range(5)]
    short = [_read({30: (100, 300)}, 0.0) for _ in range(5)]
    assert cn.choose_habit(kept + short)["habit"] == "keep_a_third"
    assert cn.choose_habit(kept + short[:4]) is None          # only 4 short games
    flat = [_read({30: (100, 300)}, 1.0) for _ in range(5)]
    assert cn.choose_habit(kept + flat) is None               # no score gap


def test_twice_your_time_needs_time_losses_where_it_happened():
    twice = [_read({35: (60, 300)}, 0.0, lost_on_time=i < 3) for i in range(6)]
    rest = [_read({35: (200, 220)}, 0.5) for _ in range(5)]
    assert cn.choose_habit(twice + rest)["habit"] == "twice_your_time"
    rest_flagging = [_read({35: (200, 220)}, 0.0, lost_on_time=True) for _ in range(5)]
    assert cn.choose_habit(twice + rest_flagging) is None     # flags just as often anyway


def test_habit_outcomes():
    assert cn.habit_outcome(_read({30: (250, 300)}, 1), "keep_a_third") == "handled"
    assert cn.habit_outcome(_read({30: (150, 300)}, 1), "keep_a_third") == "missed"
    assert cn.habit_outcome(_read({25: (150, 300)}, 1), "keep_a_third") is None
    assert cn.habit_outcome(_read({35: (60, 300)}, 0, True), "twice_your_time") == "missed"
    assert cn.habit_outcome(_read({35: (60, 300)}, 0.5), "twice_your_time") == "handled"
    assert cn.habit_outcome(_read({35: (200, 300)}, 0, True), "twice_your_time") is None
    # No habit, no chance: the gap is shown, never scored (9F Q5, 17 Dec).
    assert cn.habit_outcome(_read({25: (100, 300)}, 0), None) is None
    assert cn.habit_outcome(_read({25: (290, 300)}, 0), None) is None


def test_the_watch_counts_one_clock_chance_per_game_by_the_given_habit():
    g1 = game(gid="a", me=lambda n: 600 - 14 * n, them=lambda n: 600 - 4 * n,
              termination="timeout", result="0-1")
    g2 = game(gid="b", me=lambda n: 600 - 6 * n, them=lambda n: 600 - 5 * n)
    assert cr.chance_field_exists("time_management")
    found = cr.chances("time_management", [g1, g2], [], "twice_your_time")
    assert [(c["game_id"], c["outcome"]) for c in found] == [("a", "missed")]
    # Advice with no habit (another surface) gives no chance: the gap is
    # shown, never scored (9F Q5, signed 17 Dec), so the verdict is no_chance.
    assert cr.chances("time_management", [g1, g2], []) == []
    assert cr.judge(cr.chances("time_management", [g1, g2], []))["verdict"] == "no_chance"


def test_the_habit_is_read_from_the_last_advice():
    doc = {"events": [{"type": "advice_given", "habit": "keep_a_third"},
                      {"type": "monitoring"},
                      {"type": "advice_given", "habit": "twice_your_time"}]}
    assert cn.habit_of_topic(doc) == "twice_your_time"
    assert cn.habit_of_topic({"events": [{"type": "advice_given"}]}) is None


def test_gap_summary_words():
    behind = _read({25: (100, 400)}, 0)
    level = _read({25: (390, 400)}, 0)
    assert cn.gap_summary([behind, behind, level])["key"] == "most"
    assert cn.gap_summary([behind, level, level])["key"] == "some"
    assert cn.gap_summary([level, level, level])["key"] == "none"
    assert cn.gap_summary([behind, behind]) is None


class _Cursor:
    def __init__(self, docs):
        self.docs = docs

    def sort(self, *_a, **_k):
        return self

    def limit(self, n):
        self.docs = self.docs[:n]
        return self

    async def to_list(self, _n):
        return list(self.docs)


class _Games:
    def __init__(self, docs):
        self.docs = docs

    def find(self, *_a, **_k):
        return _Cursor(self.docs)


class _DB:
    def __init__(self, docs):
        self.games = _Games(docs)


def test_the_card_note_records_the_advice_once_with_its_habit(monkeypatch):
    from services import both_sides_review as bsr

    calls = []

    async def fake_record_once(db, uid, topic, event, surface, **kw):
        calls.append((uid, topic, event, surface, kw.get("habit"), kw.get("ref")))

    monkeypatch.setattr(cr, "record_once", fake_record_once)
    twice = [game(gid=f"t{i}", me=lambda n: 600 - 14 * n, them=lambda n: 600 - 4 * n,
                  termination="timeout" if i < 3 else "resignation") for i in range(6)]
    rest = [game(gid=f"r{i}", me=lambda n: 600 - 6 * n, them=lambda n: 600 - 5 * n) for i in range(5)]
    note = asyncio.run(bsr.clock_note_for(_DB(twice + rest), "u1", twice[0]))
    assert note["moment"] == "ending_twice"
    assert note["habit"] == "twice_your_time"
    assert not re.search(r"\d", note["line"] + note["habit_line"])
    assert calls == [("u1", "time_management", "advice_given", "home", "twice_your_time",
                      {"kind": "game_move", "id": "t0:69"})]


def test_no_backed_habit_means_no_habit_line_and_nothing_recorded(monkeypatch):
    from services import both_sides_review as bsr

    calls = []

    async def fake_record_once(*a, **k):
        calls.append(a)

    monkeypatch.setattr(cr, "record_once", fake_record_once)
    one = game(me=lambda n: 600 - 14 * n, them=lambda n: 600 - 6 * n, moves=30)
    note = asyncio.run(bsr.clock_note_for(_DB([one]), "u1", one))
    assert note["line"] and note["habit_line"] is None and calls == []


class _Topics:
    """Just enough of coaching_topics for the real record / record_once."""

    def __init__(self):
        self.docs = {}

    async def find_one(self, query, projection=None):
        doc = self.docs.get((query["user_id"], query["topic_key"]))
        return dict(doc) if doc else None

    async def update_one(self, query, update, upsert=False):
        key = (query["user_id"], query["topic_key"])
        doc = self.docs.setdefault(key, dict(update.get("$setOnInsert") or {}))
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


class _RealDB(_DB):
    def __init__(self, docs):
        super().__init__(docs)
        self.topics = _Topics()

    def __getitem__(self, name):
        assert name == cr.COLLECTION
        return self.topics


def test_the_real_record_keeps_the_habit_and_starts_the_watch_once():
    # The local-stack walk (17 Dec) found make_event refusing `habit`: the
    # faked record_once above could not see it. This one uses the real path.
    from services import both_sides_review as bsr

    twice = [game(gid=f"t{i}", me=lambda n: 600 - 14 * n, them=lambda n: 600 - 4 * n,
                  termination="timeout" if i < 3 else "resignation") for i in range(6)]
    rest = [game(gid=f"r{i}", me=lambda n: 600 - 6 * n, them=lambda n: 600 - 5 * n) for i in range(5)]
    db = _RealDB(twice + rest)
    asyncio.run(bsr.clock_note_for(db, "u1", twice[0]))
    asyncio.run(bsr.clock_note_for(db, "u1", twice[0]))   # Home opened again
    doc = db.topics.docs[("u1", "time_management")]
    assert [e["type"] for e in doc["events"]] == ["advice_given", "monitoring"]
    assert doc["events"][0]["habit"] == "twice_your_time"
    assert doc["state"] == "monitoring"
    assert cr._clock_habit("time_management", doc) == "twice_your_time"


def test_an_unknown_habit_is_refused():
    import pytest
    from datetime import datetime, timezone

    with pytest.raises(ValueError):
        cr.make_event("advice_given", datetime.now(timezone.utc), "home", habit="free text")
    ev = cr.make_event("advice_given", datetime.now(timezone.utc), "home", habit="keep_a_third")
    assert ev["habit"] == "keep_a_third"
