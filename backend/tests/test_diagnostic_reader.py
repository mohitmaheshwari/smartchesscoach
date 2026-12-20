"""What the diagnostic has seen a student do: the rules, and four students.

The students are made up and live in tests/fixtures/diagnostic_students.json,
saved answers in and reading out, so Home and Progress can build on them.
Rebuild the readings after a deliberate change:

    python tests/test_diagnostic_reader.py
"""
from __future__ import annotations

import asyncio
import json
import re
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

from services import diagnostic_reader as dr
from services.detector_probe import load_item_bank
from services.onboarding_moments import load_moments

FIXTURE = BACKEND / "tests" / "fixtures" / "diagnostic_students.json"


def _v2(*answers, **extra):
    """answers: (idea, tier, verdict[, puzzle_id])."""
    return {"version": 2, "status": "complete", "opening_tier": "mid",
            "started_at": "2026-12-01T10:00:00", **extra,
            "attempts": [{"concept": a[0], "tier": a[1], "verdict": a[2],
                          "puzzle_id": a[3] if len(a) > 3 else "p%d" % n,
                          "attempted_at": "2026-12-01T10:%02d:00" % n}
                         for n, a in enumerate(answers)]}


def _idea(reading, key):
    return next(i for i in reading["ideas"] if i["key"] == key)


U, P, M = "UNDERSTOOD", "PARTIAL", "MISSING"


# ── one miss is a question ────────────────────────────────────────────────

def test_one_miss_is_a_question_not_a_weakness():
    r = dr.read_diagnostic([_v2(("pin", "mid", M), status="in_progress")])
    pin = _idea(r, "pin")
    assert (pin["showed"], pin["sure"], pin["weakness"], pin["ask_again"]) == ("missed", False, False, True)
    assert r["next"]["kind"] == "ask_again"


def test_two_misses_at_his_level_are_a_weakness():
    r = dr.read_diagnostic([_v2(("pin", "mid", M), ("pin", "low", M))])
    assert _idea(r, "pin")["weakness"]
    assert (r["next"]["kind"], r["next"]["idea"]) == ("lesson", "pin")


def test_finding_an_easier_one_does_not_hide_two_misses_at_his_level():
    r = dr.read_diagnostic([_v2(("pin", "mid", M), ("pin", "low", U), ("pin", "mid", M))])
    assert _idea(r, "pin")["weakness"]


def test_a_harder_miss_never_counts_against_him():
    r = dr.read_diagnostic([_v2(("fork", "mid", U), ("fork", "high", M), ("fork", "high", M), ("fork", "mid", U))])
    fork = _idea(r, "fork")
    assert (fork["showed"], fork["sure"], fork["weakness"], fork["ask_again"]) == ("alone", True, False, False)


def test_one_right_and_one_wrong_is_still_a_question():
    r = dr.read_diagnostic([_v2(("fork", "mid", U), ("fork", "mid", M))])
    fork = _idea(r, "fork")
    assert (fork["showed"], fork["sure"], fork["ask_again"], fork["weakness"]) == ("alone", False, True, False)


# ── skipped, unfinished, ungraded ─────────────────────────────────────────

def test_skipped_unfinished_and_ungraded_are_never_a_weakness():
    unfinished = _v2(status="in_progress", current={"concept": "fork", "step_verdicts": [U, M]})
    skipped = {"status": "skipped", "started_at": "2026-12-02"}
    item = sorted(load_item_bank())[0]
    probes = [{"item_id": item, "verdict": v, "created_at": str(n)}
              for n, v in enumerate(["skipped", "ungradable", "skipped"])]
    r = dr.read_diagnostic([unfinished, skipped], probes, load_item_bank())
    assert r["answered"] == 0 and r["next"] is None and r["leads"] is False
    assert not any(i["weakness"] or i["showed"] == "missed" for i in r["ideas"])
    assert r["run"] == "skipped"


# ── all right ─────────────────────────────────────────────────────────────

def test_all_right_offers_something_harder_and_names_no_weakness():
    r = dr.read_diagnostic([_v2(*[(c, "mid", U) for c in ("fork", "pin", "fork", "pin")])])
    assert r["next"]["kind"] == "harder"
    assert not any(i["weakness"] for i in r["ideas"])


def test_all_right_at_the_top_level_asks_for_nothing():
    assert dr.read_diagnostic([_v2(("fork", "high", U), ("fork", "high", U))])["next"] is None


# ── each idea keeps its own name ──────────────────────────────────────────

def test_pin_skewer_and_discovered_attack_are_not_called_forks():
    r = dr.read_diagnostic([_v2(*[(c, "mid", M) for c in ("pin", "skewer", "discovered_attack") * 2])])
    for key in ("pin", "skewer", "discovered_attack"):
        assert _idea(r, key)["weakness"]
    assert _idea(r, "fork")["showed"] == "not_asked"


def test_every_concept_the_diagnostic_asks_about_has_an_idea():
    from services.diagnostic_service import CONCEPT_PRIORITY, DIAGNOSTIC_ISSUE_TYPES
    assert set(CONCEPT_PRIORITY) <= set(dr.IDEAS)
    assert {dr._OLD_LABEL[t] for t in DIAGNOSTIC_ISSUE_TYPES} <= set(dr.IDEAS)


def test_every_practice_link_is_a_topic_the_practice_page_knows():
    from services.coaching_puzzle_service import WEAKNESS_TO_PUZZLE_THEMES
    for _, _, practice in dr.IDEAS.values():
        assert practice is None or WEAKNESS_TO_PUZZLE_THEMES[practice]


# ── old runs, retakes and the first lesson ────────────────────────────────

def test_the_older_question_set_counts_too():
    old = {"status": "complete", "started_at": "2026-07-01", "attempts": [
        {"puzzle_id": str(n), "issue_type": "missed_tactic", "difficulty": "beginner",
         "is_correct": False, "attempted_at": str(n)} for n in range(2)]}
    r = dr.read_diagnostic([old])
    assert _idea(r, "tactics")["weakness"]
    assert _idea(r, "fork")["showed"] == "not_asked"


def test_a_position_met_before_does_not_prove_he_can_do_it_alone():
    first = _v2(("fork", "mid", M, "same"), status="abandoned")
    again = _v2(("fork", "mid", U, "same"), started_at="2026-12-05")
    again["attempts"][0]["attempted_at"] = "2026-12-05"
    fork = _idea(dr.read_diagnostic([again, first]), "fork")
    assert fork["showed"] == "with_help" and fork["counts"]["alone"] == 0


def test_the_same_miss_twice_is_one_miss():
    a = _v2(("fork", "mid", M, "same"))
    b = _v2(("fork", "mid", M, "same"), started_at="2026-12-05")
    assert not _idea(dr.read_diagnostic([a, b]), "fork")["weakness"]


def test_first_lesson_help_and_luck():
    bank = load_item_bank()
    reply = [k for k, i in sorted(bank.items()) if i.task == "opponent_reply"]
    yes_no = [k for k, i in sorted(bank.items()) if i.task == "concept_discrimination"]
    docs = [{"item_id": reply[0], "verdict": "correct", "hint_shown": True, "created_at": "1"}]
    docs += [{"item_id": k, "verdict": "incorrect", "created_at": "2"} for k in yes_no[:2]]
    r = dr.read_diagnostic([], docs, bank)
    assert _idea(r, "opponent_reply")["showed"] == "with_help"
    fork = _idea(r, "fork")
    assert fork["showed"] == "missed" and not fork["weakness"], "two yes/no taps are luck"


# ── games lead once there are games ───────────────────────────────────────

def test_games_lead_once_there_are_enough():
    s = [_v2(("pin", "mid", M), ("pin", "mid", M))]
    assert dr.read_diagnostic(s, analyzed_games=9)["leads"] is True
    r = dr.read_diagnostic(s, analyzed_games=10)
    assert r["leads"] is False and _idea(r, "pin")["weakness"], "the evidence stays"


# ── words ─────────────────────────────────────────────────────────────────

def test_student_words_are_short_and_have_no_numbers():
    words = [n for n, _, _ in dr.IDEAS.values()]
    for showed in dr.SHOWED:
        for sure in (True, False):
            words += [dr._say(showed, sure, do) or "" for _, do, _ in dr.IDEAS.values()]
    for text in words:
        assert not re.search(r"\d|weak|worst|gap|fail", text), text
        for sentence in re.split(r"[.!?]", text):
            assert len(sentence.split()) <= 12, text
        assert all(len(w) <= 10 for w in re.findall(r"[A-Za-z]+", text)), text


# ── the async reader ──────────────────────────────────────────────────────

class _Rows:
    def __init__(self, rows):
        self.rows, self.queries = rows, []

    def find(self, query, projection=None):
        self.queries.append(query)
        return self

    async def to_list(self, length=None):
        return self.rows

    async def count_documents(self, query, limit=None):
        return len(self.rows)


class _DB:  # no write methods on purpose: a write would raise
    def __init__(self, sessions, probes, games):
        self.diagnostic_sessions = _Rows(sessions)
        self.diagnostic_probe_attempts = _Rows(probes)
        self.game_analyses = _Rows([{}] * games)


def test_it_reads_one_student_and_writes_nothing():
    db = _DB([_v2(("pin", "mid", M), ("pin", "mid", M))], [], 2)
    r = asyncio.run(dr.load_diagnostic_reading(db, "u1"))
    assert r["leads"] and r["next"]["idea"] == "pin"
    assert db.diagnostic_sessions.queries == [{"user_id": "u1"}]
    json.dumps(r)


# ── the made-up students ──────────────────────────────────────────────────

def _students():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))["students"]


def _read(student):
    s = student["saved"]
    return dr.read_diagnostic(s["sessions"], s["probes"], load_item_bank(),
                              {k: m["rating"] for k, m in load_moments().items()},
                              s["analyzed_games"])


def test_the_students_read_as_published():
    students = _students()
    assert [s["name"] for s in students] == ["Asha", "Ben", "Chitra", "Dilip"]
    for s in students:
        assert _read(s) == s["reading"], s["name"]


def _rebuild():
    bank = load_item_bank()
    moments = load_moments()
    lesson = {task: next(k for k in sorted(moments) if bank[k].task == task)
              for task in ("concept_discrimination", "board_move", "opponent_reply")}
    asha = [("threat_response", "mid", U), ("threat_response", "high", U), ("piece_safety", "mid", U),
            ("piece_safety", "high", M), ("piece_safety", "mid", U), ("fork", "mid", U), ("fork", "high", U),
            ("pin", "mid", M), ("pin", "low", U), ("pin", "mid", M), ("skewer", "mid", P), ("calculation", "mid", M)]
    students = [
        {"name": "Asha", "who": "Finished the diagnostic. No games yet. Two pins missed at Asha's own level.",
         "saved": {"sessions": [_v2(*asha)], "probes": [], "analyzed_games": 0}},
        {"name": "Ben", "who": "Did the first lesson, answered one diagnostic position and left.",
         "saved": {"sessions": [_v2(("threat_response", "mid", M), status="in_progress")],
                   "probes": [
                       {"item_id": lesson["concept_discrimination"], "verdict": "correct", "hint_shown": False,
                        "retry_index": 0, "created_at": "2026-11-30T09:00:00"},
                       {"item_id": lesson["opponent_reply"], "verdict": "incorrect", "hint_shown": False,
                        "retry_index": 0, "created_at": "2026-11-30T09:01:00"},
                       {"item_id": lesson["opponent_reply"], "verdict": "correct", "hint_shown": True,
                        "retry_index": 1, "created_at": "2026-11-30T09:02:00"},
                       {"item_id": lesson["board_move"], "verdict": "skipped", "hint_shown": False,
                        "retry_index": 0, "created_at": "2026-11-30T09:03:00"}],
                   "analyzed_games": 3}},
        {"name": "Chitra", "who": "Took the older question set in July and got it all right. Plays a lot now, so games lead.",
         "saved": {"sessions": [{"status": "complete", "started_at": "2026-07-04T10:00:00", "attempts": [
             {"puzzle_id": "c%d" % n, "issue_type": t, "difficulty": d, "is_correct": True,
              "attempted_at": "2026-07-04T10:%02d:00" % n}
             for n, (t, d) in enumerate([("piece_safety", "beginner"), ("piece_safety", "intermediate"),
                                         ("missed_tactic", "intermediate"), ("missed_tactic", "advanced"),
                                         ("opening_knowledge", "beginner")])]}],
                   "probes": [], "analyzed_games": 10}},
        {"name": "Dilip", "who": "Never opened the diagnostic or the first lesson.",
         "saved": {"sessions": [], "probes": [], "analyzed_games": 0}},
    ]
    for s in students:
        s["reading"] = _read(s)
    FIXTURE.parent.mkdir(exist_ok=True)
    FIXTURE.write_text(json.dumps({"made_up": True, "students": students}, indent=1) + "\n",
                       encoding="utf-8", newline="\n")


if __name__ == "__main__":
    _rebuild()


def test_a_yes_no_question_counts_under_the_idea_it_asks_about():
    from types import SimpleNamespace as Item
    ask = lambda *rows: dr._probe_idea(Item(task="concept_discrimination", row_ids=rows))
    assert ask("CG-08-01", "CG-24-02") == "fork"
    assert ask("CG-09-01", "CG-24-02") == "mate_patterns"
    assert ask("CG-08-25", "CG-24-02") == "piece_safety"
    # A question about an idea the reader does not know is not called a fork.
    assert ask("CG-99-99") is None


# ---- the index on a student's probe answers (20 Dec) ----

def test_the_probe_answers_are_indexed_by_student_when_the_server_starts():
    import asyncio
    import inspect
    from services.diagnostic_reader import ensure_probe_indexes
    made = []

    class _Coll:
        async def create_index(self, key, **kw):
            made.append((key, kw))

    class _DB:
        diagnostic_probe_attempts = _Coll()

    asyncio.run(ensure_probe_indexes(_DB()))
    assert made == [("user_id", {})]
    import server
    assert "await ensure_probe_indexes(db)" in inspect.getsource(server.lifespan)
