"""Names used but never defined: the page crashes the first time one is reached.

A student who finished a board-shapes lesson and pressed "Practice in Play with
Coach" got "name 'os' is not defined" instead of a game.
"""
import asyncio
import builtins
import dis
import importlib
import types
from unittest.mock import AsyncMock, MagicMock

import chess
import pytest

# Already reported, and still to be decided: putting it right switches on coach
# messages that no student has ever seen.
WAITING = {("routes.coach_play", "fen_after")}


def _missing(module):
    """Every name the module's functions look up that nothing defines."""
    found = set()

    def walk(code):
        for step in dis.get_instructions(code):
            if step.opname in ("LOAD_GLOBAL", "LOAD_NAME"):
                name = step.argval
                if not hasattr(module, name) and not hasattr(builtins, name):
                    found.add(name)
        for const in code.co_consts:
            if isinstance(const, types.CodeType):
                walk(const)
    with open(module.__file__, encoding="utf8") as source:
        tree = compile(source.read(), module.__file__, "exec")
    for const in tree.co_consts:               # the functions, not the module's own lines
        if isinstance(const, types.CodeType):
            walk(const)
    return found


@pytest.mark.parametrize("name", ["routes.coach_play", "routes.coach",
                                  "services.caption_facts", "services.caption_pipeline"])
def test_every_name_a_function_uses_exists(name):
    missing = {(name, word) for word in _missing(importlib.import_module(name))}
    assert missing - WAITING - {(name, w) for w in ("__module__", "__name__", "__qualname__")} == set()


def test_a_board_shapes_lesson_can_be_practised_against_the_coach(monkeypatch):
    from routes import coach_play
    from services import board_geometry_service
    import coach_play as engine
    import subscription_service

    asked = []

    async def eligible(_db, user_id):
        asked.append(user_id)
        return []
    monkeypatch.setenv("PWC_BOARD_GEOMETRY", "true")
    monkeypatch.setattr(board_geometry_service, "eligible_modules", eligible)
    monkeypatch.setattr(subscription_service, "can_start_pwc_session",
                        AsyncMock(return_value={"allowed": True}))
    session = MagicMock(session_id="s1", coaching_context=None, current_fen=chess.STARTING_FEN)
    monkeypatch.setattr(engine, "start_coach_session", AsyncMock(return_value=session))
    db = MagicMock()
    for rows in ("users", "coach_sessions", "user_coaching_prescriptions", "training_plans"):
        getattr(db, rows).find_one = AsyncMock(return_value=None)
        getattr(db, rows).update_one = AsyncMock()
        getattr(db, rows).find.return_value.to_list = AsyncMock(return_value=[])
    monkeypatch.setattr(coach_play, "db", db, raising=False)
    try:
        asyncio.run(coach_play.start_play_with_coach(
            request={"user_color": "white", "geometry_focus": "knight_fork"},
            user=MagicMock(user_id="student")))
    except Exception as error:                 # the rest of the start needs a real database
        assert "'os'" not in str(getattr(error, "detail", error))
    assert asked == ["student"]


def test_a_detector_that_fails_does_not_take_the_caption_with_it(monkeypatch):
    from services import caption_facts

    def broken(*_args, **_kw):
        raise RuntimeError("a board it cannot read")
    import services.played_hangs_detector as hangs
    monkeypatch.setattr(hangs, "detect_played_hangs", broken)
    facts = caption_facts.extract_facts(
        fen_before=chess.STARTING_FEN, played_san="e4", best_move_san="d4",
        eval_before_cp=20, eval_after_cp=10, cp_loss=10, pv_after_played=["e5"],
        pv_after_best=["d5"], move_history_san=[], full_move_number=1,
        mover_is_user=True, opp_cp_loss=0)
    assert facts
