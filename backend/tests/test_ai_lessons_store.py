"""AI lessons live on their coach-memory topic; the day card reads them."""

import asyncio
import os
import re
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services import ai_lessons  # noqa: E402


class _Cursor:
    def __init__(self, docs):
        self.docs = docs

    async def to_list(self, length=None):
        return list(self.docs)


class _Coll:
    def __init__(self):
        self.docs = []

    def _match(self, d, q):
        for k, v in q.items():
            if isinstance(v, dict) and "$regex" in v:
                if not re.search(v["$regex"], str(d.get(k, ""))):
                    return False
            elif isinstance(v, dict) and "$exists" in v:
                if (k in d) != v["$exists"]:
                    return False
            elif d.get(k) != v:
                return False
        return True

    async def update_one(self, q, u, upsert=False):
        for d in self.docs:
            if self._match(d, q):
                d.update(u.get("$set", {}))
                return
        d = dict(q)
        d.update(u.get("$setOnInsert", {}))
        d.update(u.get("$set", {}))
        self.docs.append(d)

    def find(self, q, proj=None):
        return _Cursor([d for d in self.docs if self._match(d, q)])


class _DB(dict):
    def __getitem__(self, k):
        return self.setdefault(k, _Coll())


def _lesson(shown=True):
    return {
        "shown": shown, "version": "v", "need_key": "convert_won_games",
        "need_title": "Finishing a game you are winning",
        "why": "You often reach a winning game. More text.",
        "concept": {"text": "When you are winning, look for checks first.", "source": "AI general teaching sentence (no position claims)"},
        "steps": [
            {"candidate_id": "G1:m23", "role": "worked_example", "question": "Which check?", "hint": "",
             "fen": "should-not-be-stored", "expected_answer": {"move_san": "Qd8#"},
             "why": ["The best line goes Qd8#."],
             "delivery": {"tool": "home_line_board", "game_id": "G1", "move_number": 23,
                          "color": "white", "url": "/game/G1?move=23"}},
            {"candidate_id": "G2:m30", "role": "practice", "question": "Find the best move.", "hint": "",
             "delivery": {"tool": "find_better_move", "game_id": "G2", "move_number": 30,
                          "color": "black", "puzzle_id": "G2_m30", "url": "/game/G2?move=30&find=1"}},
            {"candidate_id": "G3:m31", "role": "practice", "question": "Find the best move.", "hint": "",
             "delivery": {"tool": "find_better_move", "game_id": "G3", "move_number": 31,
                          "color": "black", "puzzle_id": "G3_m31", "url": "/game/G3?move=31&find=1"}},
        ],
    }


T0 = datetime(2026, 12, 16, 10, tzinfo=timezone.utc)


def test_save_keeps_pointers_and_words_only():
    db = _DB()
    doc = asyncio.run(ai_lessons.save_lesson(db, "S", _lesson(), now=T0))
    assert doc["lesson_id"] == "convert_won_games:2026-12-16"
    stored = db["coaching_topics"].docs[0]
    assert stored["topic_key"] == "lesson:ai:convert_won_games"
    text = repr(stored["ai_lesson"])
    assert "should-not-be-stored" not in text and "Qd8" not in text  # no FEN, no move
    assert stored["ai_lesson"]["concept"] == "When you are winning, look for checks first."
    assert [s["role"] for s in stored["ai_lesson"]["steps"]] == ["worked_example", "practice", "practice"]
    assert asyncio.run(ai_lessons.save_lesson(db, "S", _lesson(shown=False), now=T0)) is None


def test_day_card_follows_answers_to_the_next_step_and_finishes():
    db = _DB()
    asyncio.run(ai_lessons.save_lesson(db, "S", _lesson(), now=T0))
    e = asyncio.run(ai_lessons.lesson_for_today(db, "S", "2026-12-16"))
    # opens on the worked example (shown, not answered)
    assert e["url"] == "/game/G1?move=23" and e["finished_at"] is None
    assert e["text"] == "You often reach a winning game." and e["steps_total"] == 2
    doc = db["coaching_topics"].docs[0]
    t1 = datetime(2026, 12, 16, 11, tzinfo=timezone.utc)
    doc["events"] = [{"type": "introduced", "answer": "wrong", "at": t1,
                      "ref": {"kind": "lesson", "id": "convert_won_games:G2:m30"}}]
    e = asyncio.run(ai_lessons.lesson_for_today(db, "S", "2026-12-16"))
    assert e["url"] == "/game/G3?move=31&find=1" and e["steps_done"] == 1
    t2 = datetime(2026, 12, 16, 12, tzinfo=timezone.utc)
    doc["events"].append({"type": "practice_completed", "answer": "completed", "at": t2,
                          "ref": {"kind": "lesson", "id": "convert_won_games:G3:m31"}})
    e = asyncio.run(ai_lessons.lesson_for_today(db, "S", "2026-12-16"))
    assert e["finished_at"] == t2  # the worked example never holds it open
    assert asyncio.run(ai_lessons.lesson_for_today(db, "S", "2026-12-17")) is None


def test_puzzle_id_maps_back_to_the_lesson_step():
    db = _DB()
    asyncio.run(ai_lessons.save_lesson(db, "S", _lesson(), now=T0))
    got = asyncio.run(ai_lessons.lesson_items_for_puzzle(db, "S", "G2_m30"))
    assert got == [{"topic_key": "lesson:ai:convert_won_games", "item_id": "convert_won_games:G2:m30",
                    "names_idea": True}]
    # the worked example has no puzzle: nothing to answer
    assert asyncio.run(ai_lessons.lesson_items_for_puzzle(db, "S", "G1_m23")) == []
    assert asyncio.run(ai_lessons.lesson_items_for_puzzle(db, "S", "G9_m1")) == []


def test_finished_today_wins_over_a_newer_open_lesson_and_uses_local_day():
    db = _DB()
    asyncio.run(ai_lessons.save_lesson(db, "S", _lesson(), now=T0))
    b = _lesson()
    b["need_key"] = "endgame_passed_pawn"
    asyncio.run(ai_lessons.save_lesson(db, "S", b, now=datetime(2026, 12, 17, 9, tzinfo=timezone.utc)))
    a_doc = [d for d in db["coaching_topics"].docs if d["topic_key"] == "lesson:ai:convert_won_games"][0]
    # Finished at 20:00 UTC on 16 Dec = 01:30 IST on 17 Dec.
    done = datetime(2026, 12, 16, 20, tzinfo=timezone.utc)
    a_doc["events"] = [{"answer": "right_alone", "at": done, "ref": {"id": "convert_won_games:G2:m30"}},
                       {"answer": "completed", "at": done,
                        "ref": {"id": "convert_won_games:G3:m31"}}]
    e = asyncio.run(ai_lessons.lesson_for_today(db, "S", "2026-12-17", tz="Asia/Kolkata"))
    assert e["lesson_id"] == "convert_won_games:2026-12-16" and e["finished_at"] == done
    e = asyncio.run(ai_lessons.lesson_for_today(db, "S", "2026-12-18", tz="Asia/Kolkata"))
    assert e["lesson_id"] == "endgame_passed_pawn:2026-12-17"


def test_find_page_gets_the_lesson_step_question_and_hint():
    db = _DB()
    lesson = _lesson()
    lesson["steps"][2]["hint"] = "Look at checks."
    asyncio.run(ai_lessons.save_lesson(db, "S", lesson, now=T0))
    got = asyncio.run(ai_lessons.lesson_step_for_puzzle(db, "S", "G3_m31"))
    assert got["question"] == "Find the best move." and got["hint"] == "Look at checks."
    assert got["step"] == 2 and got["steps_total"] == 2 and got["item_id"] == "convert_won_games:G3:m31"
    assert asyncio.run(ai_lessons.lesson_step_for_puzzle(db, "S", "G1_m23")) is None   # worked example
    assert asyncio.run(ai_lessons.lesson_step_for_puzzle(db, "T", "G3_m31")) is None   # another student


# ---------------------------------------------------------------------------
# Lesson 1 "Punish their mistake" (Step 6c): "Is there something here for you?"
# ---------------------------------------------------------------------------
def _punish_lesson():
    lesson = _lesson()
    lesson["need_key"] = "punish_their_mistake"
    lesson["steps"][1].update({"spot": True, "question": "Find the move that punishes it."})
    lesson["steps"].append({
        "candidate_id": "G4:m12", "role": "spot", "spot": False,
        "question": "Is there something here for you?",
        "delivery": {"tool": "find_better_move", "game_id": "G4", "move_number": 12,
                     "color": "black", "puzzle_id": "G4_m12", "url": "/game/G4?move=12&find=1"}})
    lesson["steps"].append({
        "candidate_id": "G5:m20", "role": "practice", "unlabelled": True, "question": "Your move.",
        "delivery": {"tool": "find_better_move", "game_id": "G5", "move_number": 20,
                     "color": "black", "puzzle_id": "G5_m20", "url": "/game/G5?move=20&find=1"}})
    return lesson


def test_a_spot_step_asks_yes_or_no_first_and_never_sends_the_truth():
    db = _DB()
    asyncio.run(ai_lessons.save_lesson(db, "S", _punish_lesson(), now=T0))
    got = asyncio.run(ai_lessons.lesson_step_for_puzzle(db, "S", "G2_m30"))
    assert got["spot"] is True and got["spot_question"] == "Is there something here for you?"
    assert got["question"] == "Find the move that punishes it."
    nothing = asyncio.run(ai_lessons.lesson_step_for_puzzle(db, "S", "G4_m12"))
    assert nothing["spot"] is True
    # The answer is not on the page before the student gives one.
    for step in (got, nothing):
        assert "chance" not in step and "role" not in step and set(step) == set(got)
    # A plain step of another lesson asks no yes / no.
    plain = asyncio.run(ai_lessons.lesson_step_for_puzzle(db, "S", "G3_m31"))
    assert plain["spot"] is False and plain["spot_question"] is None


def test_an_unlabelled_step_asks_as_before_and_names_no_idea():
    db = _DB()
    asyncio.run(ai_lessons.save_lesson(db, "S", _punish_lesson(), now=T0))
    assert asyncio.run(ai_lessons.lesson_step_for_puzzle(db, "S", "G5_m20")) is None
    got = asyncio.run(ai_lessons.lesson_items_for_puzzle(db, "S", "G5_m20"))
    assert got == [{"topic_key": "lesson:ai:punish_their_mistake", "item_id": "punish_their_mistake:G5:m20", "names_idea": False}]
    # A spot-only step is answered by its yes / no, never by a board move.
    assert asyncio.run(ai_lessons.lesson_items_for_puzzle(db, "S", "G4_m12")) == []


def test_a_spot_answer_is_graded_from_the_proof_and_kept_with_the_idea_named(monkeypatch):
    import services.answer_memory as am
    calls = []

    async def fake_record(db, user_id, topic_key, **kw):
        calls.append((user_id, topic_key, kw))
        return ["introduced"]

    monkeypatch.setattr(am, "record_answer", fake_record)
    db = _DB()
    asyncio.run(ai_lessons.save_lesson(db, "S", _punish_lesson(), now=T0))
    # A chance: "yes" is right, and the move is asked next; the yes / no is
    # its own item, so only the move finishes the step.
    out = asyncio.run(ai_lessons.spot_answered(db, "S", "G2_m30", "yes"))
    assert out == {"correct": True, "chance": True, "next": "find", "kept": ["introduced"]}
    assert calls[-1][1] == "lesson:ai:punish_their_mistake"
    assert calls[-1][2]["item_id"] == "punish_their_mistake:G2:m30:spot"
    assert calls[-1][2]["help_state"] == "idea_named" and calls[-1][2]["correct"] is True
    assert calls[-1][2]["surface"] == "ai_lesson" and calls[-1][2]["ref_kind"] == "lesson"
    out = asyncio.run(ai_lessons.spot_answered(db, "S", "G2_m30", "no"))
    assert out["correct"] is False and out["next"] == "find"
    # Proved nothing here: "no" is right and ends the step under its own item.
    out = asyncio.run(ai_lessons.spot_answered(db, "S", "G4_m12", "no"))
    assert out["correct"] is True and out["chance"] is False and out["next"] == "done"
    assert calls[-1][2]["item_id"] == "punish_their_mistake:G4:m12"
    out = asyncio.run(ai_lessons.spot_answered(db, "S", "G4_m12", "yes"))
    assert out["correct"] is False
    # Not a spot step, another student, or a bad answer: nothing kept.
    n = len(calls)
    assert asyncio.run(ai_lessons.spot_answered(db, "S", "G3_m31", "yes")) is None
    assert asyncio.run(ai_lessons.spot_answered(db, "T", "G2_m30", "yes")) is None
    assert asyncio.run(ai_lessons.spot_answered(db, "S", "G2_m30", "maybe")) is None
    assert len(calls) == n


def test_the_day_card_counts_a_spot_only_step_done_by_its_answer():
    db = _DB()
    asyncio.run(ai_lessons.save_lesson(db, "S", _punish_lesson(), now=T0))
    doc = db["coaching_topics"].docs[0]
    t1 = datetime(2026, 12, 16, 11, tzinfo=timezone.utc)
    doc["events"] = [{"type": "introduced", "answer": "right_with_help", "at": t1,
                      "ref": {"kind": "lesson", "id": "punish_their_mistake:G4:m12"}},
                     {"type": "introduced", "answer": "right_with_help", "at": t1,
                      "ref": {"kind": "lesson", "id": "punish_their_mistake:G2:m30:spot"}}]
    e = asyncio.run(ai_lessons.lesson_for_today(db, "S", "2026-12-16"))
    # The spot-only step is done; the chance step still waits for its move.
    assert e["steps_done"] == 1 and e["steps_total"] == 4
