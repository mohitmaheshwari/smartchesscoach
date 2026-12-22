"""The route turns a move number into a half-move, and refuses another
student's game.

Ask your coach in Game Review, v1 (ASK_YOUR_COACH_GAME_REVIEW.md, 20 Dec).
The page's move list does not always carry the opponent's plies, so it cannot
be counted; the half-move is worked out from the game's own `user_color`.
Get that wrong and the coach answers confidently about the wrong position.
"""
import asyncio

import pytest

from services import coach_chat as cc
from tests.test_coach_chat_game_position import GAME, PGN


class _Games:
    def __init__(self, doc):
        self.doc = doc
        self.asked = None

    async def find_one(self, query, projection=None):
        self.asked = query
        return self.doc


class _Analyses:
    def __init__(self, doc=None):
        self.doc = doc
        self.reads = 0
        self.projections = []

    async def find_one(self, query, projection=None):
        self.reads += 1
        self.projections.append(projection or {})
        return self.doc


class _DB:
    def __init__(self, game=None, analysis=None):
        self.games = _Games(game)
        self.game_analyses = _Analyses(analysis)
        self.coach_sessions = _Analyses(None)


class _User:
    user_id = "u"
    is_reviewer = False


_DEFAULT = object()


def _post(monkeypatch, body, game=_DEFAULT, analysis=None):
    from routes import coach_play

    seen = {}

    async def answer(db, **kw):
        seen.update(kw)
        return {"text": "Hello.", "source": "coach", "subject": "played",
                "subject_san": "Nxd5"}

    db = _DB({**GAME} if game is _DEFAULT else game, analysis)
    # Every test below is about how the route behaves when Ask your coach is
    # OPEN. It ships closed, so the switch is turned on here deliberately;
    # test_the_route_is_closed_unless_the_switch_is_on covers the other side,
    # and test_ask_your_coach_review_switch.py covers the switch itself.
    monkeypatch.setenv(coach_play.ASK_YOUR_COACH_FLAG, "1")
    monkeypatch.setattr(coach_play, "db", db)
    monkeypatch.setattr(cc, "too_many", lambda user_id: False)
    monkeypatch.setattr(cc, "answer_student", answer)
    handler = getattr(coach_play.coach_chat_message, "__wrapped__",
                      coach_play.coach_chat_message)
    return asyncio.run(handler(request=body, user=_User())), seen, db


def _ask(monkeypatch, **extra):
    body = {"message": "Why is this move bad?", "game_id": "g1", **extra}
    return _post(monkeypatch, body)


def test_his_own_move_five_as_black_is_the_tenth_half_move(monkeypatch):
    _, seen, _ = _ask(monkeypatch, move_number=5, is_user_move=True)
    assert seen["position"].moves[-1].san == "Nxd5"
    assert len(seen["position"].moves) == 10


def test_their_move_five_against_black_is_the_ninth(monkeypatch):
    _, seen, _ = _ask(monkeypatch, move_number=5, is_user_move=False)
    assert seen["position"].moves[-1].san == "exd5"
    assert len(seen["position"].moves) == 9


def test_the_same_numbers_the_other_way_round_when_he_had_white(monkeypatch):
    body = {"message": "Why is this move bad?", "game_id": "g1",
            "move_number": 5, "is_user_move": True}
    _, seen, _ = _post(monkeypatch, body, game={"pgn": PGN, "user_color": "white"})
    # White's 5th is exd5. Reading it as Black's would answer about Nxd5 --
    # a different position, confidently.
    assert seen["position"].moves[-1].san == "exd5"


def test_the_game_must_be_his(monkeypatch):
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as err:
        _post(monkeypatch, {"message": "hi", "game_id": "someone-elses"}, game=None)
    assert err.value.status_code == 404


def test_the_query_is_scoped_to_him_not_just_to_the_game_id(monkeypatch):
    _, _, db = _ask(monkeypatch, move_number=5, is_user_move=True)
    assert db.games.asked.get("user_id") == "u"
    assert db.games.asked.get("game_id") == "g1"


def test_a_position_sent_by_the_page_is_ignored(monkeypatch):
    # The page has no way to choose the board. If this ever starts passing a
    # page-sent FEN through, a student can be shown another game's position.
    _, seen, _ = _ask(monkeypatch, move_number=5, is_user_move=True,
                      fen="8/8/8/8/8/8/8/K6k w - - 0 1")
    assert "8/8/8/8/8/8/8/K6k" not in seen["position"].fen


def test_the_stored_cost_is_read_for_his_moves_only(monkeypatch):
    built = cc.position_from_game({**GAME}, ply=10)
    his = built.moves[-1].fen_before
    theirs = built.moves[-2].fen_before
    analysis = {"stockfish_analysis": {"move_evaluations": [
        {"fen_before": his, "cp_loss": 310, "is_opponent_move": False},
        {"fen_before": theirs, "cp_loss": 999, "is_opponent_move": True},
    ]}}
    body = {"message": "Why is this move bad?", "game_id": "g1",
            "move_number": 5, "is_user_move": True}
    _, seen, _ = _post(monkeypatch, body, analysis=analysis)
    moves = seen["position"].moves
    assert moves[-1].cost_cp == 310
    # An opponent move carries no engine truth here, so it carries no cost.
    assert moves[-2].cost_cp == 0


def test_a_live_session_still_wins_over_a_game_id(monkeypatch):
    # Both would be a board; the one he is playing is the one he is looking at.
    from routes import coach_play

    body = {"message": "hi", "game_id": "g1", "session_id": "s"}
    seen = {}

    async def answer(db, **kw):
        seen.update(kw)
        return {"text": "Hello.", "source": "coach", "subject": "board"}

    db = _DB({**GAME})
    db.coach_sessions = _Analyses({"user_id": "u", "status": "active",
                                   "current_fen": "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
                                   "user_color": "white", "move_history": []})
    monkeypatch.setattr(coach_play, "db", db)
    monkeypatch.setattr(cc, "too_many", lambda user_id: False)
    monkeypatch.setattr(cc, "answer_student", answer)
    handler = getattr(coach_play.coach_chat_message, "__wrapped__",
                      coach_play.coach_chat_message)
    asyncio.run(handler(request=body, user=_User()))
    assert seen["position"] is None
    assert seen["session"] is not None


def test_the_move_the_answer_is_about_comes_back_to_the_page(monkeypatch):
    out, _, _ = _ask(monkeypatch, move_number=5, is_user_move=True)
    assert out["subject_san"] == "Nxd5"


def test_the_hourly_limit_knows_he_has_a_board(monkeypatch):
    from routes import coach_play

    monkeypatch.setenv(coach_play.ASK_YOUR_COACH_FLAG, "1")   # open; see _post
    monkeypatch.setattr(coach_play, "db", _DB({**GAME}))
    monkeypatch.setattr(cc, "too_many", lambda user_id: True)
    handler = getattr(coach_play.coach_chat_message, "__wrapped__",
                      coach_play.coach_chat_message)
    out = asyncio.run(handler(
        request={"message": "hi", "game_id": "g1", "move_number": 5},
        user=_User()))
    assert out["source"] == "limit"
    # "Play a few moves" is the wrong advice to a student already in a game.
    assert out["response"] == cc.limit_words(in_a_game=True)


def test_the_card_he_is_looking_at_comes_with_the_position(monkeypatch):
    """The review card beside him is the written, checked explanation, so the
    chat is handed it -- in the SAME read as the engine rows, by $elemMatch on
    the one move, never the whole decryption_v5_data array (20 Dec)."""
    analysis = {"decryption_v5_data": [
        {"move_number": 5, "is_user_move": True, "move_san": "Nxd5",
         "caption": "Nxd5 allows a free piece: your knight on d5 has nothing "
                    "guarding it.", "rule_name": "R12_blunder"}]}
    res, seen, db = _post(monkeypatch,
                          {"message": "Why was this bad?", "game_id": "g1",
                           "move_number": 5, "is_user_move": True},
                          analysis=analysis)
    assert res["success"] is True
    assert seen["card"] == analysis["decryption_v5_data"][0]["caption"]
    assert seen["card_rule"] == "R12_blunder"
    assert db.game_analyses.reads == 1, "the document was read more than once"
    asked = db.game_analyses.projections[0].get("decryption_v5_data")
    assert asked == {"$elemMatch": {"move_number": 5, "is_user_move": True}}, asked


def test_no_move_number_asks_for_no_card(monkeypatch):
    _res, seen, db = _post(monkeypatch,
                           {"message": "Where did I lose this game?",
                            "game_id": "g1"})
    assert seen["card"] is None
    assert "decryption_v5_data" not in db.game_analyses.projections[0]


def test_the_grade_comes_off_the_card_not_the_analysis_row(monkeypatch):
    """The student reads the card and the chat side by side, so the chat must
    show the card's grade. The analysis row's own `evaluation` disagrees with
    it both ways -- G-S03-28 m24 is 49cp / "blunder" on the row and 9039cp on
    the card; G-S10-12 m33 is "inaccuracy" on the row where the card says
    blunder and its text says "allows a forced mate" (20 Dec)."""
    analysis = {"decryption_v5_data": [
        {"move_number": 5, "is_user_move": True, "move_san": "Nxd5",
         "caption": "You missed a forced mate.", "rule_name": "R01_mate",
         "cp_loss": 9039, "severity": "blunder",
         "severity_canonical": "blunder", "caption_severity_word": None}]}
    _res, seen, db = _post(monkeypatch,
                           {"message": "Why was this bad?", "game_id": "g1",
                            "move_number": 5, "is_user_move": True},
                           analysis=analysis)
    assert seen["card_grade"] == "blunder"
    # And it rides in the same read, with no extra field on the engine rows.
    assert db.game_analyses.reads == 1
    # "move_evaluations" holds the word, so match the field itself.
    assert all(not k.endswith(".evaluation")
               for k in db.game_analyses.projections[0]), \
        db.game_analyses.projections[0]


def test_the_word_in_the_cards_own_text_is_the_grade_it_shows(monkeypatch):
    """G-S11-27 m24: the card is built at severity "good" and its text says
    "Rxf5 was a mistake". He reads the text, so the text's word wins."""
    analysis = {"decryption_v5_data": [
        {"move_number": 5, "is_user_move": True, "move_san": "Nxd5",
         "caption": "Nxd5 was a mistake. Bxd5 was better.",
         "rule_name": "R_TIER2_capture", "severity": "good",
         "severity_canonical": "inaccuracy",
         "caption_severity_word": "mistake"}]}
    _res, seen, _db = _post(monkeypatch,
                            {"message": "Why was this bad?", "game_id": "g1",
                             "move_number": 5, "is_user_move": True},
                            analysis=analysis)
    assert seen["card_grade"] == "mistake"


def test_a_move_with_no_card_is_graded_by_its_cost(monkeypatch):
    _res, seen, _db = _post(monkeypatch,
                            {"message": "Why was this bad?", "game_id": "g1",
                             "move_number": 5, "is_user_move": True})
    assert seen["card_grade"] is None


def test_a_card_about_another_move_is_not_this_moves_evidence(monkeypatch):
    """"Where did I lose this game?" on move 24 answered about Bf4 while
    holding move 24's card, and offered Rd8# -- a mate that does not exist at
    Bf4 (shot run, 20 Dec). The card travels with its own move's name, so the
    chat can tell when the card is about a different move."""
    _result, seen, _db = _post(
        monkeypatch,
        {"game_id": "g1", "move_number": 5, "is_user_move": True,
         "message": "Where did I lose this game?"})
    assert "card_move" in seen, "the card's own move must reach the chat"


def test_the_chat_drops_a_card_whose_move_is_not_the_subject():
    from services.coach_chat import card_is_about

    assert card_is_about("Rad1", "Rad1") is True
    assert card_is_about("Rd8+", "Rd8") is True          # a card may write "+"
    assert card_is_about("Rad1", "Bf4") is False         # the shot-run bug
    assert card_is_about(None, "Bf4") is True            # nothing to go on


def test_the_route_is_closed_unless_the_switch_is_on(monkeypatch):
    """The other side of `_post`'s switch: shipped as it stands, a student
    asking about a game review is answered 404 and the page shows no chat."""
    import asyncio

    from fastapi import HTTPException

    from routes import coach_play

    monkeypatch.delenv(coach_play.ASK_YOUR_COACH_FLAG, raising=False)
    monkeypatch.setattr(coach_play, "db", _DB({**GAME}, None))
    handler = getattr(coach_play.coach_chat_message, "__wrapped__",
                      coach_play.coach_chat_message)
    with pytest.raises(HTTPException) as caught:
        asyncio.run(handler(request={"message": "Why is this move bad?",
                                     "game_id": "g1", "move_number": 5},
                            user=_User()))
    assert caught.value.status_code == 404
