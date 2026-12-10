"""Home's talk: every answer a student can give has a reply, and every chess claim is on the board."""
import chess
import pytest

from services import home_talk


@pytest.fixture(params=["practice_a", "practice_b"])
def talk(request):
    return home_talk._practice()[request.param]


def test_a_talk_says_it_is_not_about_the_reader():
    for name in home_talk.names():
        assert "not yours" in home_talk.start(name)["label"]


@pytest.mark.parametrize("cid", ["", "nobody:1", None])
def test_a_talk_that_is_not_there_is_refused(cid):
    with pytest.raises(home_talk.CannotAnswer):
        home_talk.answer({"conversation_id": cid, "turn_id": "a1", "move": "e3e4"})


def _answers(turn):
    if turn.get("input") == "choice":
        return [{"choice": c["id"]} for c in turn["choices"]] + [{"said": "um"}]
    if turn.get("input") == "move" and turn.get("fen"):
        return [{"move": m.uci()} for m in chess.Board(turn["fen"]).legal_moves]
    return []


def test_every_answer_gets_a_reply_and_no_reply_strands_them(talk):
    conv = home_talk.start(talk["id"])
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


def test_a_board_shown_again_has_a_new_id_so_the_page_redraws_it():
    name = "practice_a"
    conv = home_talk.start(name)["id"]
    first = home_talk.answer({"conversation_id": conv, "turn_id": "a2", "move": "e2c4"})["turns"]
    board = first[-1]
    assert board["id"] == "a2~1"
    second = home_talk.answer({"conversation_id": conv, "turn_id": board["id"], "move": "e2c4"})["turns"]
    assert "rook on a6" in second[1]["lines"][0]          # the second miss is told


def test_the_move_back_after_mate_gives_a_fresh_board():
    name = "practice_a"
    conv = home_talk.start(name)["id"]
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
def test_the_moves_that_matter(which, turn, move, word):
    name = which
    got = home_talk.answer({"conversation_id": home_talk.start(name)["id"], "turn_id": turn, "move": move})["turns"]
    assert got[1]["lines"][0].startswith(word)


@pytest.mark.parametrize("body", [{"move": "a1a8"}, {"move": "junk"}, {"choice": "nope"}, {}])
def test_an_answer_that_does_not_fit_is_refused(body):
    name = "practice_a"
    with pytest.raises(home_talk.CannotAnswer):
        home_talk.answer({"conversation_id": home_talk.start(name)["id"], "turn_id": "a1", **body})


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


# --- the addresses Home 2 calls -------------------------------------------------

def _client(user):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from routes import home_two
    from routes.auth import get_current_user
    app = FastAPI()
    app.include_router(home_two.router, prefix="/api")
    app.dependency_overrides[get_current_user] = lambda: user
    return TestClient(app)


def _person(role, email):
    from routes.auth import User
    return User(user_id="u", name="n", role=role, email=email)


@pytest.mark.parametrize("role,email", [("user", "someone@example.com"), ("super_admin", "someone@example.com"),
                                        ("user", None)])
def test_nobody_else_can_open_home_2(monkeypatch, role, email):
    monkeypatch.setenv("PAGE_TWO_EMAILS", "me@example.com")
    web = _client(_person(role, email))
    assert web.get("/api/home-2/talk").status_code == 404
    assert web.post("/api/home-2/talk/answer", json={}).status_code == 404


def test_the_one_account_can_play_it_through(monkeypatch):
    monkeypatch.setenv("PAGE_TWO_EMAILS", "me@example.com")
    web = _client(_person("user", "me@example.com"))
    talk = web.get("/api/home-2/talk?which=b").json()["conversation"]
    got = web.post("/api/home-2/talk/answer", json={"conversation_id": talk["id"], "turn_id": "b1q", "choice": "bishop"})
    assert got.status_code == 200 and got.json()["turns"][0]["said"] == "Move my bishop"
    assert web.get("/api/home-2/talk?which=z").status_code == 404
    assert web.post("/api/home-2/talk/answer", json={"conversation_id": talk["id"], "turn_id": "b2", "move": "a1a1"}).status_code == 409


def test_lets_play_goes_to_play_with_coach(talk):
    end = home_talk._find(talk, "end")
    assert {c["id"]: c.get("href") for c in end["choices"]} == {"play": "/play-with-coach-2", "done": None}


def test_coming_back_to_the_tab_gives_the_same_talk(talk):
    once = home_talk.start(talk["id"])
    assert once["id"] == home_talk.start(talk["id"])["id"]
