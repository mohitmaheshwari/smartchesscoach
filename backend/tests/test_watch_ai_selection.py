"""Watch phase 1 (docs/intelligent_watch_scope.md): the AI may choose, order and drop proved
stops and pick each one's question from an allowed list. It can never add a stop.
Hand-built stops only; no engine, no model, no database."""
import random

import chess
import pytest

from services.watch_session import selection as sel
from services.watch_session.writer import chosen_question, packet

# 1.e4 e5 2.Nf3 Nc6 3.Bc4 Nd4 4.Nxe5: the student (White) takes on e5, and the knight that
# Black just moved to d4 answers with Nxc2+.
GAME = [chess.Move.from_uci(u) for u in ("e2e4", "e7e5", "g1f3", "b8c6", "f1c4", "c6d4", "f3e5")]


def _fen_before(ply):
    b = chess.Board()
    for mv in GAME[:ply]:
        b.push(mv)
    return b.fen()


def stop(ply, *, topic="safety", kind="played_vs_stronger", is_user=True, line=None, weight=300, ideas=()):
    return {"ply": ply, "move_number": ply // 2 + 1, "fen": _fen_before(ply), "mover": "white",
            "is_user": is_user, "kinds": [kind], "topic": topic, "weight": weight, "ideas": list(ideas),
            "branches": [{"label": "played", "san": (line or ["?"])[0], "line_san": line or []},
                         {"label": "stronger", "san": "?", "line_san": []}]}


@pytest.fixture
def preset_topics(monkeypatch):
    """teach_once reads a stop's topic and ideas from its engine lines (tested in
    test_watch_teaches.py); these hand-built stops keep the topic they were given."""
    from services.watch_session import picker
    monkeypatch.setattr(picker, "stop_topic", lambda s: s["topic"])
    monkeypatch.setattr(picker, "stop_ideas", lambda s: list(s.get("ideas") or []))


def offered():
    return [stop(6, line=["Nxe5", "Nxc2+"]), stop(2, topic="plan", line=["Nf3", "Nc6"]),
            stop(4, topic="missed_win", line=["Bc4", "Nd4"]), stop(5, is_user=False, topic="mate", line=["Nd4", "Nxe5"])]


def test_an_id_the_model_made_up_never_becomes_a_stop():
    stops = offered()
    answer = {"chosen": [{"id": "s99", "question": "play"}, {"id": "s6", "question": "play"},
                         {"id": "s6", "question": "play"}, {"id": "nonsense", "question": "play"}], "why": "x"}
    shown, rec = sel.apply_selection(stops, answer, fallback=stops[:1])
    assert [s["ply"] for s in shown] == [6]
    assert rec["ignored_ids"] == ["s99", "nonsense"]


def test_any_answer_at_all_returns_only_offered_stops():
    stops = offered()
    plies = {s["ply"] for s in stops}
    rng = random.Random(7)
    junk = [None, [], "s6", {"chosen": "s6"}, {"chosen": [None, 5, "s6"]}, {"chosen": [{"id": 6}]}]
    for _ in range(300):
        ids = [rng.choice(["s2", "s4", "s5", "s6", "s7", "s0", "", "S6", "s6 ", "x"]) for _ in range(rng.randint(0, 8))]
        junk.append({"chosen": [{"id": i, "question": rng.choice(["play", "their_last_move", "mate", ""])}
                                for i in ids], "why": "w"})
    for answer in junk:
        shown, _ = sel.apply_selection(stops, answer, fallback=stops[:2])
        assert shown, answer
        assert {s["ply"] for s in shown} <= plies, answer
        for s in shown:
            assert s["question"] in sel.allowed_questions(next(o for o in stops if o["ply"] == s["ply"]))


def test_a_question_the_stop_does_not_allow_becomes_the_plain_one():
    stops = offered()
    shown, rec = sel.apply_selection(stops, {"chosen": [{"id": "s2", "question": "their_last_move"}]}, fallback=[])
    assert shown[0]["question"] == "play" and rec["questions_reset"] == ["s2"]


def test_no_topic_more_than_twice():
    stops = [stop(p, topic="safety", line=["Nxe5", "Nxc2+"]) for p in (2, 3, 4, 6)]
    shown, rec = sel.apply_selection(stops, {"chosen": [{"id": f"s{p}", "question": "play"} for p in (2, 3, 4, 6)]},
                                     fallback=[])
    assert len(shown) == 2 and rec["over_topic"] == ["s4", "s6"]


def test_no_usable_answer_gives_the_codes_own_choice():
    stops = offered()
    shown, rec = sel.apply_selection(stops, {"chosen": []}, fallback=[stops[2]])
    assert [s["ply"] for s in shown] == [4] and rec["source"] == "fallback"


def test_a_model_that_fails_leaves_todays_session(preset_topics):
    def ask(*_a):
        raise RuntimeError("model down")
    shown, not_shown, rec = sel.select_stops(offered(), ask, game=GAME)
    assert rec["source"] == "fallback" and "model down" in rec["error"]
    assert {s["ply"] for s in shown} | {s["ply"] for s in not_shown} <= {2, 4, 5, 6}


def test_the_model_is_never_shown_moves_or_lines():
    cands = sel.describe_candidates(offered(), {})
    text = sel.selection_prompt(cands, {"rating": 1100})
    for san in ("Nxe5", "Nxc2", "Bc4", "Nd4"):
        assert san not in text


def test_a_quiet_move_only_the_engine_plays_is_not_offered(preset_topics):
    quiet = stop(4, topic="plan", line=["Bc4", "Nd4"])
    quiet["branches"][1]["label"] = "best"          # stronger players do not play it either
    seen = {}

    def ask(system, prompt, schema, model):
        seen["prompt"] = prompt
        return {"chosen": [{"id": "s4", "question": "play"}], "why": ""}, 0.0
    shown, _not_shown, rec = sel.select_stops([quiet, stop(6, line=["Nxe5", "Nxc2+"])], ask, game=GAME)
    assert "s4" not in rec["offered"] and '"s4"' not in seen["prompt"]
    assert [s["ply"] for s in shown] == [6] and rec["source"] == "fallback"


def test_the_opponent_question_needs_the_piece_they_just_moved_to_answer(preset_topics):
    def ask(system, prompt, schema, model):
        return {"chosen": [{"id": "s6", "question": "their_last_move"}], "why": ""}, 0.01
    shown, _n, rec = sel.select_stops([stop(6, line=["Nxe5", "Nxc2+"])], ask, game=GAME)
    s = shown[0]
    assert s["question"] == "their_last_move" and "_their_last" not in s
    assert chosen_question(s) == "Your opponent just moved their knight to d4. What is it aiming at?"
    facts = packet({**s, "branches": []})       # the engine lines are not needed for this fact
    said = next(v for k, v in facts.items() if "opening question" in k)
    assert "their knight" in said and "d4" in said
    # Another piece answers: the question is not allowed and falls back to the plain one.
    shown, _n, rec = sel.select_stops([stop(6, line=["Nxe5", "Qg5"])], ask, game=GAME)
    assert shown[0]["question"] == "play" and rec["questions_reset"] == ["s6"]
    assert chosen_question(shown[0]) is None


def test_switch_is_off_unless_set(monkeypatch):
    monkeypatch.delenv(sel.SELECTION_ENV, raising=False)
    assert not sel.selection_on()
    monkeypatch.setenv(sel.SELECTION_ENV, "1")
    assert sel.selection_on()


def test_a_good_find_offered_is_never_cut_to_none():
    stops = offered() + [stop(3, kind="good_find", topic="good_find", line=["Nc6", "Bc4"], weight=400)]
    shown, rec = sel.apply_selection(stops, {"chosen": [{"id": "s6", "question": "play"}]}, fallback=[])
    assert {s["ply"] for s in shown} == {3, 6} and rec["praise_restored"] == "s3"


def test_the_model_is_told_the_memory_once_for_the_game():
    text = sel.selection_prompt([], None, {"fork": "struggling", "mate_in_one": "solid_alone"})
    assert '"still working on"' in text and '"fork"' in text and '"does alone"' in text


def test_code_rank_puts_weak_ideas_then_praise_and_keeps_the_limits():
    mem = {"fork": "struggling", "mate_in_one": "solid_alone"}
    stops = [stop(2, topic="safety", ideas=["fork"], weight=100),
             stop(4, kind="good_find", topic="good_find", weight=50),
             stop(6, topic="missed_win", weight=900),
             stop(8, topic="mate", ideas=["mate_in_one"], weight=800),
             stop(10, topic="mate", ideas=["mate_in_one"], weight=700)]
    ranked = sel.code_rank(stops, mem)
    by_importance = [s["ply"] for s in sorted(ranked, key=lambda s: s["importance"])]
    assert by_importance == [2, 4, 6, 8]          # the second idea-done-alone stop is left out
    assert [s["ply"] for s in sel.code_rank(stops, mem, limit=2)] == [2, 4]
