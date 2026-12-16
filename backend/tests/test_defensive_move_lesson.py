"""The defensive move lesson (Milestone 8B): a strong student's lesson from
his own games, graded on engine facts, kept in coach memory with honest help,
and the next activity decided by his answers."""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

import chess
import pytest

os.environ.setdefault("JWT_SECRET", "test-only-secret")

from services import answer_memory as am  # noqa: E402
from services import curriculum_map as cm  # noqa: E402
from services import defensive_move_lesson as dm  # noqa: E402

# A made-up position (not from any student): Black's pawn on e4 has just
# attacked the knight on f3.
FEN = "rnbqkbnr/pppp1ppp/8/8/4p3/5N2/PPPPPPPP/RNBQKB1R w KQkq - 0 3"
ITEM = {
    "fen": FEN, "best": "f3d4", "best_san": "Nd4", "accept": ["f3d4", "f3g5"], "accept_san": ["Nd4", "Ng5"],
    "game": "a2a3", "game_san": "a3", "reply": "e4f3", "reply_san": "exf3", "piece": "knight",
    "square": "f3", "attacker": "pawn", "attacker_square": "e4", "level": "standard",
    "phase": "practice", "last_san": "e4", "id": dm.item_id(FEN),
}
NOW = datetime(2026, 12, 16, 12, tzinfo=timezone.utc)


def test_the_lesson_is_the_curriculum_idea_and_its_memory_topic():
    assert dm.IDEA_ID in cm.curriculum_map()
    assert dm.TOPIC_KEY == "lesson:theme:defensive_move"
    assert dm.PREREQ_ID in cm.curriculum_map()[dm.IDEA_ID].after
    # Its answers count toward the idea's standing (not a theme-drill copy).
    assert dm.SURFACE not in cm.OWN_STORE_SURFACES


def test_every_memory_decision_has_a_lesson_activity():
    assert set(dm.NEXT) == set(am.DECISIONS.values())
    assert dm.NEXT["worked_example"]["phase"] == "worked"
    assert dm.NEXT["harder_unseen_position"]["phase"] == "harder"


def test_help_is_honest():
    assert dm.help_state("practice", False) == "none"
    assert dm.help_state("harder", False) == "none"
    assert dm.help_state("practice", True) == "hint"
    for named in ("show", "guided", "worked"):
        assert dm.help_state(named, False) == "idea_named"
    assert am.evidence_level(True, dm.help_state("guided", False)) == am.RIGHT_WITH_HELP
    assert am.evidence_level(True, dm.help_state("practice", False)) == am.RIGHT_ALONE


def test_a_sealed_item_comes_back_a_changed_one_does_not_and_the_answer_cannot_be_read():
    import base64

    token = dm.sign_item(ITEM)
    assert dm.read_item(token) == ITEM
    assert dm.read_item(token[:-4] + ("AAAA" if not token.endswith("AAAA") else "BBBB")) is None
    assert dm.read_item("junk") is None
    raw = base64.urlsafe_b64decode(token.encode() + b"==")
    assert b"f3d4" not in raw and b"Nd4" not in raw


def test_the_page_never_carries_the_answer_in_the_clear():
    v = {**ITEM, "side": "white", "ok": True}
    page = dm.page_item(v, "practice", "e4", None)
    assert set(page) == {"token", "id", "fen", "side", "phase", "level", "last_san", "last_uci"}


def test_grade_right_also_right_and_his_own_game_move():
    assert dm.grade(ITEM, "f3d4")["text"] == "Yes. Nd4 keeps the position."
    assert dm.grade(ITEM, "f3g5")["text"] == "Yes. Ng5 keeps the position. Nd4 does too."
    own = dm.grade(ITEM, "a2a3")
    assert own["correct"] is False
    assert own["text"] == "Not this one. After a3, exf3 takes your knight. Nd4 keeps the position. Ng5 works too."
    assert "game_was" not in own
    other = dm.grade(ITEM, "h2h3")
    assert other["text"] == "Not this one. Nd4 keeps the position. Ng5 works too."
    assert other["game_was"] == "In your game you played a3."
    assert dm.grade(ITEM, "e1e5")["legal"] is False


def test_when_several_moves_hold_none_is_shown_as_the_only_one():
    # Coordinator, 16 Dec (Mohit's Step 8 point): never present one engine
    # suggestion as the only answer when others hold. Every move grade()
    # accepts is within ACCEPT_CP of the best, from the same engine run.
    one = {**ITEM, "accept": ["f3d4"], "accept_san": ["Nd4"], "level": "harder"}
    assert dm.grade(one, "a2a3")["text"] == "Not this one. After a3, exf3 takes your knight. The move was Nd4."
    assert dm.grade(one, "h2h3")["text"] == "Not this one. The move was Nd4."
    assert dm.show_step(one)["best"] == "The move that keeps the position is Nd4."

    two = ITEM
    assert dm.show_step(two)["best"] == "Nd4 keeps the position. Ng5 works too."

    five = {**ITEM, "accept": ["f3d4", "f3g5", "f3h4", "f3e5", "f3g1"],
            "accept_san": ["Nd4", "Ng5", "Nh4", "Ne5", "Ng1"]}
    many = "Nd4 keeps the position. Ng5, Nh4 and Ne5 work too."
    assert dm.show_step(five)["best"] == many
    assert dm.grade(five, "a2a3")["text"] == "Not this one. After a3, exf3 takes your knight. " + many
    assert dm.grade(five, "h2h3")["text"] == "Not this one. " + many
    # Every move named is one the grader accepts, and the student's wrong move
    # is never among them.
    for item in (one, two, five):
        board = chess.Board(item["fen"])
        named = {board.san(chess.Move.from_uci(u)) for u in item["accept"]}
        text = dm.show_step(item)["best"]
        assert all(san in named for san in item["accept_san"][:1 + dm.OTHERS_NAMED] if san in text)
        assert dm.grade(item, item["accept"][-1])["correct"] is True


def test_hints_are_board_facts():
    assert dm.hint(ITEM, 1)["text"] == "Your opponent's last move was e4."
    two = dm.hint(ITEM, 2)
    assert two["text"] == "Your knight on f3 can be taken by the pawn on e4."
    assert two["arrow"] == ["e4", "f3"]


def _rows(results, assisted=False):
    return [{"puzzle_id": f"{dm.SURFACE}:p{i}", "correct": ok, "at": NOW + timedelta(minutes=i),
             "assisted": assisted, "surface": dm.SURFACE, "item": f"p{i}"} for i, ok in enumerate(results)]


def _decision(rows):
    st = cm.standing_from_attempts(rows)
    return am.learning_state(st, rows)["decision"]


def test_three_wrong_first_answers_lead_to_the_worked_example():
    assert dm.NEXT[_decision(_rows([False, False, False]))]["phase"] == "worked"


def test_three_right_alone_lead_to_harder_positions():
    assert dm.NEXT[_decision(_rows([True, True, True]))]["phase"] == "harder"


def test_right_only_with_help_leads_to_less_help():
    assert dm.NEXT[_decision(_rows([True, True], assisted=True))]["phase"] == "practice"


def test_answered_items_are_never_asked_again():
    doc = {"events": [
        {"surface": dm.SURFACE, "ref": {"id": "defensive_move:abc"}},
        {"surface": dm.SURFACE, "ref": {"id": "defensive_move:def:threat"}},
        {"surface": "other", "ref": {"id": "defensive_move:zzz"}},
    ]}
    assert dm.answered_ids(doc) == ["defensive_move:abc", "defensive_move:def"]


ENGINE = os.environ.get("STOCKFISH_TEST_PATH",
                        "C:/Users/MIISCO/tools/stockfish_dl/stockfish/stockfish-windows-x86-64-avx2.exe")


@pytest.mark.skipif(not os.path.exists(ENGINE), reason="no engine here")
def test_verify_on_a_made_up_position():
    import chess.engine

    eng = chess.engine.SimpleEngine.popen_uci(ENGINE)
    eng.configure({"Threads": 1, "Hash": 16})
    try:
        v = dm.verify(FEN, "a2a3", eng, depth=12)
        assert v["ok"], v
        assert (v["piece"], v["square"], v["attacker"]) == ("knight", "f3", "pawn")
        assert v["reply"] == "e4f3"
        assert "a2a3" not in v["accept"]
        board = chess.Board(FEN)
        assert all(chess.Move.from_uci(m) in board.legal_moves for m in v["accept"])
        # A move that answers the threat is not a lesson position.
        assert dm.verify(FEN, "f3d4", eng, depth=12)["ok"] is False
    finally:
        eng.quit()
