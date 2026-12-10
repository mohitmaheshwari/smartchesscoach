"""Play with Coach 2 changes nothing on today's page."""
import asyncio
import json
from pathlib import Path

import pytest
from fastapi import HTTPException

from coach_play import coach_game_session as cgs
from routes import coach_play as route
from services import opening_lesson_plan, opening_practice_play as op, page_two
from services import unified_pwc_coaching, unified_pwc_coaching_2


def _run(coro):
    return asyncio.run(coro)


REQUIRED = {"status": cgs.SessionStatus.ACTIVE, "created_at": cgs.datetime.now(cgs.timezone.utc)}


def _session(**more):
    return cgs.CoachGameSession(session_id="s", user_id="u", user_color="white",
                               **REQUIRED, **more)


# ── which coach ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("doc", [{}, {"pwc2": False}, {"experience_version": "unified_v1"}])
def test_any_other_game_keeps_todays_coach(doc):
    assert route._unified_coaching(doc) is unified_pwc_coaching


def test_a_game_from_the_second_page_has_the_new_one():
    assert route._unified_coaching({"pwc2": True}) is unified_pwc_coaching_2


# ── the mark ────────────────────────────────────────────────────────────────

def test_an_ordinary_game_is_stored_exactly_as_before():
    assert "pwc2" not in _session().to_dict()


def test_the_mark_lives_through_every_save():
    doc = _session(pwc2=True).to_dict()
    assert doc["pwc2"] is True
    assert cgs.CoachGameSession.from_dict(doc).to_dict()["pwc2"] is True


class _User:
    user_id, email = "u", "somebody@example.com"


class _Sessions:
    def __init__(self):
        self.query = None

    def find(self, query, _fields=None):
        self.query = query
        return self

    def sort(self, *_):
        return self

    def limit(self, *_):
        return self

    async def to_list(self, _n):
        return []


def test_each_page_picks_up_only_its_own_game(monkeypatch):
    sessions = _Sessions()
    monkeypatch.setattr(route, "db", type("db", (), {"coach_sessions": sessions}))
    _run(route.get_active_coach_sessions(pwc2=False, user=_User()))
    assert sessions.query["pwc2"] == {"$ne": True}
    _run(route.get_active_coach_sessions(pwc2=True, user=_User()))
    assert sessions.query["pwc2"] is True


def test_the_second_page_is_shut_to_everybody_else():
    from routes.page_two import require_page_two
    assert not page_two.page_two_on(_User())
    with pytest.raises(HTTPException) as refused:
        _run(require_page_two(_User()))
    assert refused.value.status_code == 404


# ── the words beside an opening practice ────────────────────────────────────

FEN = "rnbqkb1r/pp3pp1/2p2B1p/3p4/3P4/2N2N2/PP2PPPP/R2QKB1R b KQkq - 0 7"
HISTORY = [{"by": "coach", "move": "Qxf6", "uci": "d8f6", "fen_before": FEN}]


def test_the_practice_words_are_todays_words():
    practice = {"fen": FEN, "user_color": "white", "replies": []}
    today = op.position_note({"move_history": HISTORY}, practice)
    assert today.startswith("Qxf6 takes your bishop")
    assert op.position_note({"move_history": HISTORY, "pwc2": True}, practice) != today
    assert op._first_words({"move_history": []}, practice, False) == op.ASK_OPENING


def test_the_reply_met_before_is_still_named():
    start = "rnbqkbnr/pppp1ppp/8/4p3/2B1P3/8/PPPP1PPP/RNBQK1NR b KQkq - 1 2"
    last = {"by": "coach", "move": "a6", "uci": "a7a6", "fen_before": start,
            "fen_after": "rnbqkbnr/1ppp1ppp/p7/4p3/2B1P3/8/PPPP1PPP/RNBQK1NR w KQkq - 0 3"}
    history = [{"by": "player", "move": "Bc4"}, last]
    practice = {"fen": start, "user_color": "white",
                "replies": [{"pos": " ".join(start.split()[:4]), "uci": "a7a6", "n": 1}]}
    said = "You have met this reply in your own games."
    assert said in op.position_note({"move_history": history}, practice)
    assert said not in (op.position_note({"move_history": history, "pwc2": True}, practice) or "")


def test_todays_lesson_has_no_spoken_words():
    plan = _run(opening_lesson_plan.build_lesson_plan(None, "", "italian-game"))
    plan = plan or _run(opening_lesson_plan.build_lesson_plan(None, "", "london-system"))
    assert plan and '"speak' not in json.dumps(plan, default=str)


# ── the files of today's page ───────────────────────────────────────────────

ROOT = Path(__file__).resolve().parents[2]
TODAY = [
    "backend/services/unified_pwc_coaching.py",
    "backend/services/fast_eval_service.py",
    "frontend/src/pages/CoachPlay.jsx",
    "frontend/src/components/LichessBoard.jsx",
]


def test_todays_page_does_not_read_the_second_one():
    for name in TODAY:
        assert "pwc2" not in (ROOT / name).read_text(encoding="utf8"), name
