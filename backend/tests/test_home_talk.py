"""Home's talk: every answer a student can give has a reply, and every chess claim is on the board."""
import chess
import pytest

from services import home_talk


@pytest.fixture(params=["practice_a", "practice_b"])
def talk(request, monkeypatch):
    monkeypatch.setenv(home_talk.SETTING, request.param)
    return home_talk._practice()[request.param]


def test_no_talk_unless_it_is_switched_on(monkeypatch):
    monkeypatch.delenv(home_talk.SETTING, raising=False)
    assert home_talk.for_home() is None
    with pytest.raises(home_talk.CannotAnswer):
        home_talk.answer({"conversation_id": "practice_a:x", "turn_id": "a1", "move": "e3e4"})


def _answers(turn):
    if turn.get("input") == "choice":
        return [{"choice": c["id"]} for c in turn["choices"]] + [{"said": "um"}]
    if turn.get("input") == "move" and turn.get("fen"):
        return [{"move": m.uci()} for m in chess.Board(turn["fen"]).legal_moves]
    return []


def test_every_answer_gets_a_reply_and_no_reply_strands_them(talk):
    conv = home_talk.for_home()
    waiting, done, ended = [t for t in conv["turns"]], set(), False
    while waiting:
        turn = waiting.pop()
        if turn["id"] in done or turn["id"].count("~") and int(turn["id"].split("~")[1].split(":")[0]) > 3:
            continue
        done.add(turn["id"])
        for body in _answers(turn):
            got = home_talk.answer({"conversation_id": conv["id"], "turn_id": turn["id"], **body})["turns"]
            if not got:
                ended = True
                continue
            assert got[0]["kind"] == "student"
            assert any(t.get("input") for t in got), (turn["id"], body)
            assert len({t["id"] for t in got}) == len(got)
            waiting += got
    assert ended


def test_a_board_shown_again_has_a_new_id_so_the_page_redraws_it(monkeypatch):
    monkeypatch.setenv(home_talk.SETTING, "practice_a")
    conv = home_talk.for_home()["id"]
    first = home_talk.answer({"conversation_id": conv, "turn_id": "a2", "move": "e2c4"})["turns"]
    board = first[-1]
    assert board["id"] == "a2~1"
    second = home_talk.answer({"conversation_id": conv, "turn_id": board["id"], "move": "e2c4"})["turns"]
    assert "rook on a6" in second[1]["lines"][0]          # the second miss is told


def test_the_move_back_after_mate_gives_a_fresh_board(monkeypatch):
    monkeypatch.setenv(home_talk.SETTING, "practice_a")
    conv = home_talk.for_home()["id"]
    got = home_talk.answer({"conversation_id": conv, "turn_id": "a1", "move": "f3e5"})["turns"]
    assert "input" not in got[2] and chess.Board(got[2]["fen"]).is_checkmate()
    back = home_talk.answer({"conversation_id": conv, "turn_id": got[-1]["id"], "choice": "again"})["turns"]
    assert next(t for t in back if t["kind"] == "moment")["id"] == "a1~1"
    on = home_talk.answer({"conversation_id": conv, "turn_id": got[-1]["id"], "choice": "on"})["turns"]
    assert next(t for t in on if t["kind"] == "moment")["id"] == "a2"      # a new board has had no tries yet


@pytest.mark.parametrize("which,turn,move,word", [
    ("practice_a", "a1", "e3e4", "Good."), ("practice_a", "a2", "e2a6", "There it is."),
    ("practice_b", "b2", "e5e4", "Good."), ("practice_b", "b2", "f3e4", "That's what you played"),
    ("practice_b", "b3", "e6f8", "That's it."), ("practice_b", "b3", "a4c4", "That's what Black was hoping."),
])
def test_the_moves_that_matter(monkeypatch, which, turn, move, word):
    monkeypatch.setenv(home_talk.SETTING, which)
    got = home_talk.answer({"conversation_id": home_talk.for_home()["id"], "turn_id": turn, "move": move})["turns"]
    assert got[1]["lines"][0].startswith(word)


@pytest.mark.parametrize("body", [{"move": "a1a8"}, {"move": "junk"}, {"choice": "nope"}, {}])
def test_an_answer_that_does_not_fit_is_refused(monkeypatch, body):
    monkeypatch.setenv(home_talk.SETTING, "practice_a")
    with pytest.raises(home_talk.CannotAnswer):
        home_talk.answer({"conversation_id": home_talk.for_home()["id"], "turn_id": "a1", **body})


def test_the_mate_warnings_are_exactly_the_moves_that_allow_mate(talk):
    for sid, step in talk["steps"].items():
        if "moves" not in step:
            continue
        for name, moves in step["moves"].items():
            turn = home_talk._find(talk, sid)
            says_mate = any("it's mate" in l or l.endswith("Mate.") and "what you played" in l
                            for l in step["replies"][name][0][0].get("lines", []))
            for uci in moves:
                b = chess.Board(turn["fen"])
                b.push_uci(uci)
                mates = False
                for m in list(b.legal_moves):
                    b.push(m)
                    mates = mates or b.is_checkmate()
                    b.pop()
                assert mates == says_mate, (sid, uci)


def test_coming_back_to_the_tab_gives_the_same_talk(talk):
    once = home_talk.for_home()
    assert once["id"] == home_talk.for_home()["id"]
