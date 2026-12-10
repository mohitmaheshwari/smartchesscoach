"""Moment selection, student context, and where the turn is written.

2026-12-08. Three properties this protects:

  1. The shortlist is not mistake-severity alone, and it reads `eval_before`
     with the game's COLOUR. That field is white-relative; reading it as the
     student's made "he was winning" backwards for every black game, and the
     first version of this selector shipped that bug into a measurement.
  2. The coach is handed what the student has actually said before, from the
     stores that already hold it, with developer-testing answers labelled.
  3. The turn is written into `reflection_sessions`. There is no eighth store.

No database, no engine, no model: the db is a fake and the engine is absent,
which is also how the degradation paths get tested.

Run: python3 -m pytest backend/tests/test_coaching_conversation_runtime.py
"""
import asyncio
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services.coaching_conversation import ActKind, CoachAct, StudentReply  # noqa: E402
from services.coaching_conversation_runtime import (  # noqa: E402
    REFLECTION_KIND,
    build_student_context,
    engine_says_fine,
    legal_demonstration_moves,
    open_conversation,
    quiet_outcome,
    record_turn,
    select_moments,
)

MISTAKE_FEN = "r1b2rk1/ppp1n3/4p1p1/5nQR/2B1q3/2P5/PBPP1PP1/2KR4 w - - 1 17"


class FakeCursor:
    def __init__(self, rows):
        self._rows = list(rows)

    def sort(self, *args, **kw):
        return self

    def limit(self, *args, **kw):
        return self

    def __aiter__(self):
        async def gen():
            for row in self._rows:
                yield row

        return gen()


class FakeCollection:
    def __init__(self, rows=()):
        self.rows = list(rows)
        self.writes = []

    async def find_one(self, query, projection=None):
        for row in self.rows:
            if all(row.get(k) == v for k, v in query.items()):
                return dict(row)
        return None

    def find(self, query, projection=None):
        matched = [r for r in self.rows
                   if all(r.get(k) == v for k, v in query.items())]
        return FakeCursor(matched)

    async def update_one(self, query, update, upsert=False):
        self.writes.append({"query": query, "update": update, "upsert": upsert})
        return None


class FakeDB:
    def __init__(self, **collections):
        for name in ("users", "games", "game_analyses", "reflection_sessions",
                     "player_accepted_causes"):
            setattr(self, name, collections.get(name) or FakeCollection())


def analysis(*moves):
    return {"game_id": "g1", "stockfish_analysis": {"move_evaluations": list(moves)}}


def move(**kw):
    base = {"move": "Rh8+", "move_number": 17, "is_opponent_move": False,
            "fen_before": MISTAKE_FEN, "cp_loss": 0}
    base.update(kw)
    return base


# ------------------------------------------------------------ moment selection

def test_eval_before_is_read_with_the_games_colour():
    """+325 means White is winning. For a black player it means he is losing."""
    row = move(move_number=20, cp_loss=229, eval_before=325)
    as_white = select_moments(analysis(row), user_is_white=True)
    as_black = select_moments(analysis(row), user_is_white=False)
    assert as_white[0]["reason"] == "threw_away_a_win"
    assert as_black[0]["reason"] == "serious_mistake"  # he was already losing


def test_erring_while_winning_is_not_throwing_the_win_away():
    """The first real game this ran on: +729 before, 206cp error, +523 after.

    The label said he had thrown the win away. He was still winning by five
    pawns. The name has to be earned by the subtraction, not by the error size.
    """
    kept = select_moments(analysis(move(move_number=31, cp_loss=206,
                                        eval_before=729)), user_is_white=True)
    assert kept[0]["reason"] == "error_while_winning"

    lost = select_moments(analysis(move(move_number=31, cp_loss=700,
                                        eval_before=729)), user_is_white=True)
    assert lost[0]["reason"] == "threw_away_a_win"
    # And a thrown-away win still outranks an error that kept one.
    assert lost[0]["interest"] > kept[0]["interest"]


def test_without_a_colour_the_winning_test_does_not_fire_at_all():
    """Guessing is worse than not answering."""
    row = move(move_number=20, cp_loss=229, eval_before=325)
    assert select_moments(analysis(row))[0]["reason"] == "serious_mistake"


def test_the_shortlist_is_not_severity_alone():
    moments = select_moments(analysis(
        move(move_number=6, cp_loss=74),
        move(move_number=12, cp_loss=0, is_best=True,
             human_policy_top_cp_loss=269),
        move(move_number=20, cp_loss=545, eval_before=130),
        move(move_number=30, cp_loss=0, is_best=True, is_critical=True),
    ), user_is_white=True)
    reasons = {m["reason"] for m in moments}
    assert "found_what_peers_miss" in reasons
    assert "a_choice_worth_discussing" in reasons
    assert "found_it_under_pressure" in reasons
    assert len(moments) == 4


def test_a_mate_score_is_never_a_severity_or_a_position():
    """eval_before -9990 is a mate flag, not an assessment."""
    moments = select_moments(analysis(
        move(move_number=25, cp_loss=0, is_best=True, is_critical=True,
             eval_before=-9990, mate_info={"mate_in": 1}),
    ), user_is_white=False)
    assert moments == []


def test_moments_are_capped_and_spread_over_the_game():
    rows = [move(move_number=n, cp_loss=300) for n in range(10, 20)]
    moments = select_moments(analysis(*rows), user_is_white=True)
    assert len(moments) <= 4
    numbers = [m["move_number"] for m in moments]
    assert numbers == sorted(numbers)
    assert all(b - a > 2 for a, b in zip(numbers, numbers[1:]))


def test_opponent_moves_are_never_selected():
    assert select_moments(analysis(
        move(move_number=14, cp_loss=500, is_opponent_move=True)),
        user_is_white=True) == []


# ------------------------------------------------------------ student context

def test_what_he_chose_becomes_something_the_board_can_match():
    db = FakeDB(
        users=FakeCollection([{"user_id": "u1", "rating": 1100}]),
        player_accepted_causes=FakeCollection([
            {"user_id": "u1", "selected_option_id": "missed_capture"},
            {"user_id": "u1", "selected_option_id": "missed_check"},
        ]),
    )
    student = asyncio.run(build_student_context(db, "u1"))
    assert student.rating == 1100
    assert set(student.difficulty_tags) == {"misses_captures", "misses_checks"}
    assert any("capture" in d for d in student.known_difficulties)


def test_the_coach_is_told_the_students_rating_from_the_projects_resolver():
    """users.rating is not where the answer lives for a real account.

    The seeded pilot account carried assessed_rating 786 on a user doc with no
    `rating` field, and the coach was handed rating=None -- writing for nobody,
    on the one product whose differentiator is being rating-aware. The resolver
    is asked first; a stored rating is the fallback, never silence.
    """
    db = FakeDB(users=FakeCollection([{"user_id": "u1", "assessed_rating": 786}]))
    assert asyncio.run(build_student_context(db, "u1")).rating == 786


def test_the_dev_account_is_developer_testing_whatever_it_answers():
    """§5. Every answer typed while building this was typed as this account."""
    db = FakeDB(
        users=FakeCollection([{"user_id": "dev_user_local", "rating": 900}]),
        reflection_sessions=FakeCollection([
            {"user_id": "dev_user_local", "reflection_kind": REFLECTION_KIND,
             "coaching": {"student_said": "I was testing the send button",
                          "about": "move 18 b5",
                          "remember": {"interpretation": "he rushes captures"}}},
        ]),
    )
    student = asyncio.run(build_student_context(db, "dev_user_local"))
    assert student.is_developer_testing is True, (
        "an interpretation on the record must not launder a developer's answer "
        "into behavioural evidence")


def test_a_demo_account_is_developer_testing_too():
    db = FakeDB(users=FakeCollection([{"user_id": "u9", "is_demo": True}]))
    assert asyncio.run(build_student_context(db, "u9")).is_developer_testing is True


def test_an_ordinary_account_is_not_developer_testing():
    db = FakeDB(users=FakeCollection([{"user_id": "u1", "rating": 1100}]))
    assert asyncio.run(build_student_context(db, "u1")).is_developer_testing is False


def test_old_form_answers_are_labelled_developer_testing():
    db = FakeDB(reflection_sessions=FakeCollection([
        {"user_id": "u1", "reflection_kind": "game_review_event",
         "response": {"selected_option_id": "thought_piece_safe"}},
    ]))
    student = asyncio.run(build_student_context(db, "u1"))
    assert student.is_developer_testing is True
    assert student.past_answers[0]["said"].startswith("not noticing")


def test_a_real_conversation_turn_is_read_back_as_his_words():
    db = FakeDB(reflection_sessions=FakeCollection([
        {"user_id": "u1", "reflection_kind": REFLECTION_KIND,
         "coaching": {"student_said": "I thought the trade was fine",
                      "about": "move 24 Bxb4",
                      "student_disagreed": True,
                      "focus_san": "Bxb4",
                      "remember": {"interpretation": "He does not notice attacks",
                                   "alternatives_open": ["he saw it and judged it"]}}},
    ]))
    student = asyncio.run(build_student_context(db, "u1"))
    assert student.past_answers[0]["said"] == "I thought the trade was fine"
    assert student.open_interpretations[0]["corrected_by_student"] is True
    # A real answer means this is no longer only developer testing.
    assert student.is_developer_testing is False


def test_a_missing_store_is_not_an_error():
    class Broken:
        async def find_one(self, *a, **kw):
            raise RuntimeError("no collection")

        def find(self, *a, **kw):
            raise RuntimeError("no collection")

    db = FakeDB()
    db.users = Broken()
    db.player_accepted_causes = Broken()
    db.reflection_sessions = Broken()
    student = asyncio.run(build_student_context(db, "u1"))
    assert student.rating is None and student.difficulty_tags == ()


# ------------------------------------------------------------------ persistence

def test_the_turn_goes_into_reflection_sessions_and_keeps_his_words():
    from services.coaching_conversation import ActKind, CoachAct, InputMode

    db = FakeDB()
    act = CoachAct(kind=ActKind.EXPLAIN, text="He can just take it.",
                   input_mode=InputMode.NONE, focus_san="Rh8+",
                   remember={"interpretation": "did not check the reply"})
    rid = asyncio.run(record_turn(
        db, user_id="u1", game_id="g1", move_number=17, facts=None, act=act,
        reply=StudentReply(text="I thought he had to move the king",
                           moves_played=("Rh8+", "Kg7")),
        student_disagreed=True))
    assert rid.startswith("cc_")
    assert len(db.reflection_sessions.writes) == 1
    written = db.reflection_sessions.writes[0]
    assert written["upsert"] is True
    doc = written["update"]["$set"]
    assert doc["reflection_kind"] == REFLECTION_KIND
    coaching = doc["coaching"]
    assert coaching["student_said"] == "I thought he had to move the king"
    assert coaching["student_moves"] == ["Rh8+", "Kg7"]
    assert coaching["student_disagreed"] is True
    assert coaching["remember"]["interpretation"] == "did not check the reply"
    assert coaching["coach_said"] == "He can just take it."


def _recorded(db, user_id="u1"):
    from services.coaching_conversation import ActKind, CoachAct
    asyncio.run(record_turn(db, user_id=user_id, game_id="g1", move_number=17,
                            facts=None, act=CoachAct(kind=ActKind.EXPLAIN, text="x")))
    return db.reflection_sessions.writes[0]["update"]["$set"]


def test_the_owners_pilot_turns_are_labelled_as_testing():
    """Keep the pilot's own testing out of the first students' evidence.

    The pilot runs on the owner's real production account, so nothing about
    the account itself separates his evaluation from a student being coached.
    The flag that opens the feature for him is what marks his rows.
    """
    db = FakeDB(users=FakeCollection([
        {"user_id": "owner", "feature_flags": {
            "coaching_conversation": {"enabled": True, "tester": True}}}]))
    assert _recorded(db, "owner")["evidence_class"] == "tester"


def test_a_real_students_turns_are_labelled_as_a_students():
    """An account the pilot is merely switched on for is still a student."""
    db = FakeDB(users=FakeCollection([
        {"user_id": "s1", "feature_flags": {
            "coaching_conversation": {"enabled": True}}}]))
    assert _recorded(db, "s1")["evidence_class"] == "student"


def test_an_unreadable_account_is_unknown_not_a_student():
    """Requirement 8: unknown tester status is never filed as student evidence.

    An earlier version returned False here, which is the quiet direction to
    fail in -- nothing downstream could tell an unreadable account's row from
    a real measurement.
    """
    class Broken(FakeCollection):
        async def find_one(self, *a, **kw):
            raise RuntimeError("no primary available")

    assert _recorded(FakeDB(users=Broken()))["evidence_class"] == "unknown"


def test_a_missing_account_is_unknown_not_a_student():
    """No account found is not evidence about a student either."""
    assert _recorded(FakeDB(users=FakeCollection([])))["evidence_class"] == "unknown"


def test_the_three_labels_are_the_only_ones_written():
    """A fourth value would break every query written against these three."""
    from services.coaching_conversation_runtime import (
        EVIDENCE_STUDENT, EVIDENCE_TESTER, EVIDENCE_UNKNOWN)

    assert {EVIDENCE_TESTER, EVIDENCE_STUDENT, EVIDENCE_UNKNOWN} == {
        "tester", "student", "unknown"}


def test_a_failed_write_does_not_break_the_review():
    from services.coaching_conversation import ActKind, CoachAct

    class ReadOnly(FakeCollection):
        async def update_one(self, *a, **kw):
            raise RuntimeError("not authorized on chess_coach to execute update")

    db = FakeDB(reflection_sessions=ReadOnly())
    rid = asyncio.run(record_turn(
        db, user_id="u1", game_id="g1", move_number=17, facts=None,
        act=CoachAct(kind=ActKind.EXPLAIN, text="x")))
    assert rid.startswith("cc_")  # the turn still happened for the student


def test_no_engine_means_nothing_to_say_rather_than_an_error(monkeypatch):
    monkeypatch.setattr(
        "services.coaching_conversation_runtime._engine_path", lambda: None)
    result = asyncio.run(open_conversation(
        FakeDB(), user_id="u1", game_id="g1",
        moment={"move_number": 17, "played_san": "Rh8+",
                "fen_before": MISTAKE_FEN, "stored": {}}))
    assert result["available"] is False
    assert result["act"]["kind"] == "silent"
    assert result["outcome"] == "failed"          # the page offers a retry


def test_a_silent_coach_says_whether_it_failed_or_chose_to():
    """Until 2026-12-10 both reached the student as "this move was fine"."""
    quiet = CoachAct(kind=ActKind.SILENT, rationale="nothing happened")
    down = CoachAct(kind=ActKind.SILENT, rationale="model unavailable: Timeout")
    held = CoachAct(kind=ActKind.SILENT, rationale="held: ...", held=True)
    spent = CoachAct(kind=ActKind.SILENT, rationale="budget spent (3/3)")
    assert [quiet_outcome(a) for a in (quiet, down, held, spent)] == [
        "quiet", "failed", "failed", "quiet"]


@pytest.mark.parametrize("stored, fine", [
    ({"cp_loss": 0, "evaluation": "best"}, True),
    ({"cp_loss": 25, "evaluation": "good"}, True),
    ({"cp_loss": 60, "evaluation": "inaccuracy"}, False),
    ({"cp_loss": 8, "evaluation": "blunder"}, False),   # a missed mate
    ({"cp_loss": 300, "evaluation": "good"}, False),
    ({"evaluation": "best"}, False),
    ({"cp_loss": 0}, False),
    ({}, False),
])
def test_only_the_engine_can_call_a_move_fine(stored, fine):
    assert engine_says_fine({"stored": stored}) is fine


# --------------------------------------------------------------- demonstration

def test_a_demonstrated_line_gets_no_engine_reply():
    """Both sides of the line are his. §3."""
    out = legal_demonstration_moves(MISTAKE_FEN, ["Rh8+", "Kg7"])
    assert out["ok"] is True
    assert out["accepted"] == ["Rh8+", "Kg7"]
    # Two moves in, two moves out. Nothing was played for him.
    assert out["fen"].split()[0] != MISTAKE_FEN.split()[0]
    assert " w " in out["fen"]  # after his two moves it is White to move again


def test_an_illegal_demonstration_says_which_move_and_what_was_legal():
    out = legal_demonstration_moves(MISTAKE_FEN, ["Rh8+", "Kh7"])
    assert out["ok"] is False
    assert out["rejected"] == "Kh7"
    assert out["accepted"] == ["Rh8+"]
    assert set(out["legal"]) == {"Kf7", "Kg7", "Kxh8"}


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))


# --------------------------------------------------------- preparing evidence

def test_warming_fills_the_cache_so_the_first_interaction_skips_the_engine(
        monkeypatch):
    """§3. The student pays 6.75s of search at the moment he lands on a move.

    Warming moves that to review-open, where he is reading anyway. Measured on
    the pilot box: cold 6.75s, warm 0.0ms.
    """
    import services.coaching_conversation_runtime as rt
    from services.coaching_moment_facts import cached_moment_facts

    built = []

    def fake_build(*, fen_before, played_san, move_number, engine, stored=None,
                   **kw):
        built.append((fen_before, played_san))
        return "facts-for-" + played_san

    spawned = []

    class FakeEngineCtx:
        def __init__(self, **kw):
            spawned.append(kw)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(rt, "_engine_path", lambda: "stockfish")
    monkeypatch.setattr(rt, "build_moment_facts", fake_build)
    monkeypatch.setattr(rt, "cached_moment_facts", lambda **kw: None)
    monkeypatch.setitem(sys.modules, "stockfish_service",
                        type(sys)("stockfish_service"))
    sys.modules["stockfish_service"].StockfishEngine = FakeEngineCtx

    moments = [
        {"move_number": 18, "played_san": "b5", "fen_before": MISTAKE_FEN,
         "stored": {}},
        {"move_number": 31, "played_san": "Rd1", "fen_before": MISTAKE_FEN,
         "stored": {}},
    ]
    warmed = asyncio.run(rt.warm_moments(moments))
    assert warmed == 2
    assert [s for _, s in built] == ["b5", "Rd1"]
    assert len(spawned) == 1, "one engine for the whole review, not one per move"


def test_warming_never_breaks_the_review(monkeypatch):
    """The only thing warming changes is who waits, so it may never raise."""
    import services.coaching_conversation_runtime as rt

    def boom():
        raise RuntimeError("no engine here")

    monkeypatch.setattr(rt, "_engine_path", boom)
    monkeypatch.setattr(rt, "cached_moment_facts", lambda **kw: None)
    assert asyncio.run(rt.warm_moments(
        [{"move_number": 1, "played_san": "e4", "fen_before": MISTAKE_FEN}])) == 0


def test_warming_does_not_research_what_is_already_known(monkeypatch):
    import services.coaching_conversation_runtime as rt
    monkeypatch.setattr(rt, "cached_moment_facts", lambda **kw: "already here")
    monkeypatch.setattr(rt, "_engine_path",
                        lambda: pytest.fail("must not start an engine"))
    assert asyncio.run(rt.warm_moments(
        [{"move_number": 1, "played_san": "e4", "fen_before": MISTAKE_FEN}])) == 0
