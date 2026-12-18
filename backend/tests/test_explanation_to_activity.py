"""A new explanation changes what the student sees (9G-R148 gate, FAIL 1).

S11 on D5: copy A typed "I didn't see their threat", copy B typed "I saw it
but worked it out wrong". On D6 both cards were the same as the card with no
explanation: B's words were not read, and A's Develop row was hidden because
Monday's Develop row was done.

Coordinator, 18 Dec: typed words count; never put words in his mouth; the
follow-up always offers a saw-it-but-misjudged choice; a Develop row done
before a newer explanation comes back once, of the method's kind.
"""
from datetime import date, datetime, timedelta, timezone

import pytest

from services import daily_plan as dp
from services import home_two_student as h2
from services import objective_reading as orr
from tests.test_home_two_typed_answers import qd4
from tests.test_objective_method import LEAD, _explain, _lead
from tests.test_objectives_lead import _write
from tests.test_objectives_picker import _DB

DAY = date(2026, 12, 17)                                  # Thursday; the week starts on the 14th
MONDAY_DONE = datetime(2026, 12, 14, 9, 1, 59, tzinfo=timezone.utc)
SAID = datetime(2026, 12, 16, 10, 0, tzinfo=timezone.utc)
TYPED_B = "I saw it but worked it out wrong"


def _week(done_at=MONDAY_DONE, task_id="develop:probe:2026-12-14"):
    """Monday's card, its Develop row done."""
    return [{"day": "2026-12-14", "tasks": [{"id": task_id, "slot": "develop", "kind": "develop",
                                            "develop": "probe", "done_at": done_at}]}]


# --------------------------------------------------------------------------
# 1. Typed words count
# --------------------------------------------------------------------------
@pytest.mark.parametrize("words", [TYPED_B, "I calculated it wrong", "I miscalculated the line",
                                   "I saw the threat but counted it wrong"])
def test_typed_saw_it_but_misjudged_reads_as_miscalculated(words):
    assert orr.explanation_code(None, words) == "miscalculated"


@pytest.mark.parametrize("words", ["I saw the check", "I saw it but I had 10 seconds left",
                                   "I didn't see their threat."])
def test_other_words_keep_their_reading(words):
    assert orr.explanation_code(None, words) != "miscalculated"


def test_with_no_anthropic_key_the_app_model_reads_the_words(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv(orr.EXPLAIN_FALLBACK_MODEL_ENV, raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "x")
    assert orr.explain_model() == "gpt-4o-mini"
    monkeypatch.setenv(orr.EXPLAIN_FALLBACK_MODEL_ENV, "some-model")
    assert orr.explain_model() == "some-model"
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    assert orr.explain_model() == orr.EXPLAIN_MODEL
    # No key at all: no call (a blank key still sends the words out).
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    monkeypatch.setenv("OPENAI_API_KEY", "")
    assert orr.explain_model() is None


def test_the_model_prompt_offers_miscalculated():
    assert "miscalculated" in orr._LLM_SYSTEM


def test_typed_b_reads_as_saw_misjudged_in_the_talk():
    one = qd4()
    turns = h2.reply_turns(one, "", TYPED_B)
    kept = h2.reading_only({"conversation_id": h2.conversation_id(one), "turn_id": h2.ASK,
                            "said": TYPED_B}, turns)
    assert kept["choice"] == "saw_misjudged" and kept["typed"] is True and "said" not in kept


# --------------------------------------------------------------------------
# 3. The follow-up always offers "I saw it, but I judged it wrong"
# --------------------------------------------------------------------------
def test_the_follow_up_always_offers_a_saw_it_but_misjudged_choice():
    q = h2.follow_up(qd4(), "unread", "")
    ids = [c["id"] for c in q["choices"]]
    assert any(i in ("saw", "considered", "saw_misjudged") for i in ids), ids
    assert ids[-1] == "unsure" and len(ids) == len(set(ids))


def test_tapping_it_ends_on_working_out_the_line():
    one = qd4()
    turns = h2.after_the_second_question(one, h2.FOLLOW, {"turn_id": h2.FOLLOW, "choice": "saw_misjudged"})
    assert turns and turns[0]["read"] == "saw_misjudged"
    assert h2.HEARD["saw_misjudged"] in " ".join(" ".join(t.get("lines") or []) for t in turns)


# --------------------------------------------------------------------------
# 2. Never put words in his mouth: the replay after a reload
# --------------------------------------------------------------------------
def test_a_typed_answer_replays_as_his_own_words_never_a_label():
    one = qd4()
    out = h2.replayed(one, {"turn_id": h2.ASK, "choice": "saw_misjudged", "typed": True})
    text = repr(out[0])
    assert h2.OWN_WORDS in text and h2.MISJUDGED["label"] not in text and "not sure" not in text.lower()
    assert len(out) > 1                                   # the coach carries on from the reading


def test_an_unread_typed_answer_is_asked_again():
    one = qd4()
    out = h2.replayed(one, {"turn_id": h2.ASK, "choice": "unread"})     # an older row: no typed flag
    assert h2.OWN_WORDS in repr(out[0]) and "not sure" not in repr(out[0]).lower()
    assert out[-1]["id"] == h2.FOLLOW and out[-1].get("choices")


def test_a_tap_still_replays_as_the_tap():
    one = qd4()
    out = h2.replayed(one, {"turn_id": h2.ASK, "choice": "missed"})
    assert h2.OWN_WORDS not in repr(out)


# --------------------------------------------------------------------------
# 4. A new explanation changes the card
# --------------------------------------------------------------------------
async def _copy(answer, said=""):
    db = _DB()
    await _write(db, LEAD, "repair", "seen", title="Answer the threat to your king first", lead=True)
    before = dp.objective_task(await _lead(db), 1500, today=DAY, history=_week())
    await _explain(db, answer, said=said, when=SAID)
    return before, await _lead(db)


@pytest.mark.asyncio
async def test_a_shows_probe_b_shows_calculation_and_neither_is_the_old_card():
    before, a = await _copy("missed", "I didn't see their threat.")
    _, b = await _copy(None, TYPED_B)
    task_a = dp.objective_task(a, 1500, today=DAY, history=_week())
    task_b = dp.objective_task(b, 1500, today=DAY, history=_week())
    assert task_a and task_a["develop"] == "probe" and task_a["url"] == dp.DEVELOP_KINDS["probe"]["url"]
    assert task_b and task_b["develop"] == "calculation"
    assert task_b["url"] == dp.DEVELOP_KINDS["calculation"]["url"]
    assert before is None or before["id"] not in (task_a["id"], task_b["id"])
    assert task_a["id"] != task_b["id"]
    # A new id, so Monday's done row does not count for it.
    assert task_a["id"] != "develop:probe:2026-12-14" and ":said:" in task_a["id"]


@pytest.mark.asyncio
async def test_once_per_explanation_not_every_day():
    _, a = await _copy("missed", "I didn't see their threat.")
    task = dp.objective_task(a, 1500, today=DAY, history=_week())
    # He does it on Thursday: on Friday it does not come back.
    done = _week() + [{"day": "2026-12-17", "tasks": [{**task, "done_at": SAID + timedelta(days=1)}]}]
    assert dp.objective_task(a, 1500, today=DAY + timedelta(days=1), history=done) is None


@pytest.mark.asyncio
async def test_an_explanation_older_than_the_done_row_changes_nothing():
    _, a = await _copy("missed")
    assert dp.objective_task(a, 1500, today=DAY, history=_week(done_at=SAID + timedelta(hours=1))) is None
    # A string time, as an old row may hold, is read the same way.
    later = (SAID + timedelta(hours=1)).isoformat()
    assert dp.objective_task(a, 1500, today=DAY, history=_week(done_at=later)) is None


@pytest.mark.asyncio
async def test_no_done_row_keeps_the_plain_weekly_id():
    _, a = await _copy("missed")
    task = dp.objective_task(a, 1500, today=DAY, history=[])
    assert task["id"] == "develop:probe:2026-12-14"


# --------------------------------------------------------------------------
# Fresh items: a calculation row that comes back brings positions he has not done
# --------------------------------------------------------------------------
class _Cursor:
    def __init__(self, docs):
        self.docs = docs

    async def to_list(self, n):
        return list(self.docs)

    def __aiter__(self):
        self._it = iter(self.docs)
        return self

    async def __anext__(self):
        try:
            return next(self._it)
        except StopIteration:
            raise StopAsyncIteration


class _Coll:
    def __init__(self, docs):
        self.docs = docs

    def find(self, *a, **k):
        return _Cursor(self.docs)


def _move(n):
    return {"move_number": n, "fen_before": "8/8/8/8/8/8/8/K6k w - - 0 1", "move": "Ka2",
            "best_move": "a1b1", "pv_after_best": ["h1g1", "b1c1", "g1f1"], "cp_loss": 300, "eval_before": 0}


@pytest.mark.asyncio
async def test_positions_he_worked_out_are_not_served_again():
    from services.calculation_test import pick_test_positions

    class DB:
        games = _Coll([{"game_id": "G1", "user_color": "white"}])
        game_analyses = _Coll([{"game_id": "G1", "stockfish_analysis": {"move_evaluations": [_move(10), _move(20)]}}])

    every = await pick_test_positions(DB(), "u", count=3)
    fresh = await pick_test_positions(DB(), "u", count=3, skip={"G1:10"})
    assert [p["move_number"] for p in every] == [10, 20]
    assert [p["move_number"] for p in fresh] == [20]


@pytest.mark.asyncio
async def test_two_analysis_rows_of_one_game_give_its_position_once():
    from services.calculation_test import pick_test_positions

    class DB:
        games = _Coll([{"game_id": "G1", "user_color": "white"}])
        game_analyses = _Coll([{"game_id": "G1", "stockfish_analysis": {"move_evaluations": [_move(10)]}}] * 2)

    assert [p["move_number"] for p in await pick_test_positions(DB(), "u", count=3)] == [10]


def test_the_card_never_says_he_chose_another_move():
    # B typed "I saw it but worked it out wrong": the row must not quote him
    # as saying something else (9G-R148 re-run, D6).
    from services import coaching_objective as co
    assert "chose another move" not in co.METHOD_REASONS["miscalculated"]
