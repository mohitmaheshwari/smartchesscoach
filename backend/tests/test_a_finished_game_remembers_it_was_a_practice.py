"""Ending a game must not forget that the game was an opening practice.

`opening_practice` was written to the document by a `$set` in
routes/coach_play.py and never declared on `CoachGameSession`. Three things
then lined up:

  * `from_dict` filters out fields it does not know -- it says so in its own
    comment -- so loading the session dropped the field;
  * `to_dict` is `asdict()`, so it could not put back what was dropped;
  * `_save_session` writes with `replace_one`, which replaces the WHOLE
    document rather than patching it.

So `/coach/play/end` -- resign AND normal end, through `end_coach_session` --
erased the field, and `/coach/play/opening-practice/card` went silent on a
game that was a practice. `day_task` carries a comment about the same trap
two fields above, which is how often this one bites.

These tests fail on the old dataclass and pass on the new one.
"""
import asyncio
import sys
from datetime import datetime, timezone
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

from coach_play.coach_game_session import (  # noqa: E402
    CoachGameSession, _save_session,
)

# The shape services/opening_practice_play.session_fields returns.
PRACTICE = {
    "fen": "r1bqkbnr/pppp1ppp/2n5/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R b KQkq - 0 1",
    "user_color": "white",
    "lesson_key": "italian_game",
    "objective_key": "develop_before_attacking",
}


def _doc(**extra):
    base = {
        "session_id": "s1",
        "user_id": "u1",
        "status": "active",
        "user_color": "white",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "current_fen": "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
    }
    base.update(extra)
    return base


def test_the_round_trip_keeps_the_practice():
    session = CoachGameSession.from_dict(_doc(opening_practice=PRACTICE))
    assert session.opening_practice == PRACTICE
    assert session.to_dict()["opening_practice"] == PRACTICE


def test_a_game_that_is_not_a_practice_stores_an_empty_practice():
    """Empty must read the same as absent to every reader."""
    stored = CoachGameSession.from_dict(_doc()).to_dict()
    assert stored["opening_practice"] == {}


class _Sessions:
    """replace_one with MongoDB's real semantics: the whole document goes."""

    def __init__(self, doc):
        self.doc = doc

    async def replace_one(self, flt, replacement):
        assert flt == {"session_id": replacement["session_id"]}
        self.doc = dict(replacement)

    async def update_one(self, _flt, update):
        """Dotted $set, as the card uses to remember what it prepared."""
        for dotted, value in (update.get("$set") or {}).items():
            head, _, tail = dotted.partition(".")
            if tail:
                self.doc.setdefault(head, {})[tail] = value
            else:
                self.doc[head] = value


class _Db:
    def __init__(self, doc):
        self.coach_sessions = _Sessions(doc)


def test_saving_the_session_does_not_erase_the_practice():
    """This is the write end_coach_session makes when a student resigns."""
    doc = _doc(opening_practice=PRACTICE)
    db = _Db(dict(doc))
    session = CoachGameSession.from_dict(dict(doc))
    session.status = session.status  # unchanged; the end path also sets these
    asyncio.run(_save_session(db, session))
    assert db.coach_sessions.doc.get("opening_practice") == PRACTICE


# ─────────────────── what the card does with each of those ───────────────────

def _card(stored):
    """Run the card's gate against a session document."""
    import services.opening_practice_play as opp

    async def _prepare(_db, _user_id, practice):
        return {"ready": True, "replies": []}

    original = opp._prepare
    opp._prepare = _prepare
    try:
        return asyncio.run(opp.card(
            _Db({}),
            {"session_id": "s1", "user_id": "u1", "move_history": [],
             "opening_practice": stored},
        ))
    finally:
        opp._prepare = original


def test_the_card_still_answers_for_a_game_that_was_saved_and_ended():
    """The surviving field has to get past the card's gate, not just exist."""
    doc = _doc(opening_practice=PRACTICE)
    db = _Db(dict(doc))
    asyncio.run(_save_session(db, CoachGameSession.from_dict(dict(doc))))
    assert _card(db.coach_sessions.doc["opening_practice"]) is not None


def test_the_card_stays_quiet_when_the_game_was_never_a_practice():
    assert _card({}) is None
    assert _card(None) is None
