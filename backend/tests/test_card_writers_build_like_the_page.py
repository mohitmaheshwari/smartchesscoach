"""Every script that saves review cards builds them the way the game page does.

The generator's defaults are for the first analysis: learning writes on (each
lesson counted as shown) and model polish on. Seven scripts that rebuild and
SAVE cards used those defaults, and five did not pass the game id, so the
hand-written captions were skipped and then written over. They now go through
review_build.build_for_saving. Fake database; no Mongo, no model.
"""
from __future__ import annotations

import ast
import asyncio
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

from services import review_build  # noqa: E402
import services.game_decryption_v5_service as v5  # noqa: E402


class _Col:
    def __init__(self, doc):
        self.doc = doc

    async def find_one(self, q, proj=None):
        return dict(self.doc) if self.doc and self.doc.get("game_id") == q.get("game_id") else None


class _Db:
    def __init__(self, game, analysis):
        self.games = _Col(game)
        self.game_analyses = _Col(analysis)


GAME = {"game_id": "g1", "pgn": "1. e4 e5", "user_color": "black", "user_id": "owner"}
ANALYSIS = {"game_id": "g1", "user_id": "owner",
            "stockfish_analysis": {"move_evaluations": [{"move_number": 1}],
                                   "opponent_move_evaluations": [{"move_number": 1, "o": 1}]}}


def _fake_generator(seen, plan_out=None):
    async def fake(pgn, color, moves, user_id, db, **kw):
        seen.update(pgn=pgn, color=color, moves=moves, user_id=user_id, **kw)
        if plan_out is not None:
            kw["game_teaching_plan_output"].update(plan_out)
        return [{"move_san": "e5", "caption": "x"}]
    return fake


def test_it_builds_as_the_owner_with_the_game_id_and_no_side_effects(monkeypatch):
    seen = {}
    monkeypatch.setattr(v5, "generate_game_decryption_v5", _fake_generator(seen))
    cards, update = asyncio.run(review_build.build_for_saving(_Db(GAME, ANALYSIS), "g1"))
    assert cards and seen["user_id"] == "owner" and seen["color"] == "black"
    assert seen["game_id"] == "g1"
    assert seen["persist_learning_side_effects"] is False
    assert seen["allow_llm_polish"] is False
    assert seen["opponent_move_evaluations"] == [{"move_number": 1, "o": 1}]
    assert update["$set"]["decryption_v5_version"] == v5.V5_COACHING_VERSION
    assert isinstance(update["$set"]["decryption_v5_generated_at"], str)
    assert update["$unset"] == {"game_teaching_plan": ""}       # no plan: old one goes


def test_a_new_plan_is_saved_with_the_cards(monkeypatch):
    seen = {}
    monkeypatch.setattr(v5, "generate_game_decryption_v5", _fake_generator(seen, {"formula_id": "f"}))
    _, update = asyncio.run(review_build.build_for_saving(_Db(GAME, ANALYSIS), "g1"))
    assert update["$set"]["game_teaching_plan"] == {"formula_id": "f"}
    assert "$unset" not in update


def test_missing_inputs_build_nothing(monkeypatch):
    monkeypatch.setattr(v5, "generate_game_decryption_v5", _fake_generator({}))
    assert asyncio.run(review_build.build_for_saving(_Db(None, ANALYSIS), "g1")) == (None, None)
    assert asyncio.run(review_build.build_for_saving(_Db(dict(GAME, pgn=""), ANALYSIS), "g1")) == (None, None)


# The first analysis (analysis_worker) is where a game's lessons are counted,
# once; the generator itself is not a writer.
_FIRST_ANALYSIS = {"analysis_worker.py", "services/game_decryption_v5_service.py"}


def _writers():
    for path in sorted(list(BACKEND.glob("scripts/*.py")) + list(BACKEND.glob("routes/*.py"))
                       + list(BACKEND.glob("services/*.py")) + [BACKEND / "analysis_worker.py"]):
        rel = path.relative_to(BACKEND).as_posix()
        src = path.read_text(encoding="utf8", errors="replace")
        if rel in _FIRST_ANALYSIS or "generate_game_decryption_v5(" not in src:
            continue
        if '"decryption_v5_data":' not in src:
            continue                               # builds cards but never saves them
        yield rel, ast.parse(src)


def test_no_card_writer_uses_the_generator_defaults():
    bad = []
    for rel, tree in _writers():
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            f = node.func
            name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", None)
            if name != "generate_game_decryption_v5":
                continue
            kw = {k.arg: k.value for k in node.keywords}
            persist = kw.get("persist_learning_side_effects")
            ok = (isinstance(persist, ast.Constant) and persist.value is False
                  and "allow_llm_polish" in kw and "game_id" in kw)
            if not ok:
                bad.append(f"{rel}:{node.lineno}")
    assert not bad, "saves cards built with the generator defaults: " + ", ".join(bad)


def _calls(rel):
    tree = ast.parse((BACKEND / rel).read_text(encoding="utf8", errors="replace"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            f = node.func
            if (f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", None)) == "generate_game_decryption_v5":
                yield node


def test_the_first_analysis_asks_no_model():
    """R155: the worker built with allow_llm_polish on, and each of its three model paths was
    off only because compose does not pass its variable."""
    calls = list(_calls("analysis_worker.py"))
    assert calls, "the first analysis no longer builds cards here: move this guard"
    for node in calls:
        kw = {k.arg: k.value for k in node.keywords}
        polish = kw.get("allow_llm_polish")
        assert isinstance(polish, ast.Constant) and polish.value is False, f"analysis_worker.py:{node.lineno}"


def test_the_model_free_narrative_pass_does_not_wait_for_the_model_flag():
    src = (BACKEND / "services/game_decryption_v5_service.py").read_text(encoding="utf8")
    assert "if allow_llm_polish and mistakes_to_enhance" not in src
    assert "if mistakes_to_enhance:" in src
