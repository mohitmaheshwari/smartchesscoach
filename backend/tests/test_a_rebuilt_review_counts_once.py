"""Building a review again must not change what we know about the student.

The game page builds a game's cards again whenever the card version goes up.
Each rebuild added the game to the student's habit numbers once more, and a
reviewer who opened the game had it added to their own, with cards written for
the reviewer's rating and saved on the student's game.
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

import routes.caption_authoring as authoring
import routes.coach as coach
import routes.games as games_route
from services import game_decryption_v5_service as v5
from services import player_habits_service as habits

OLD = v5.V5_COACHING_VERSION - 1
REPORT = {
    "time_management": {"score": 70},
    "overall_habits_score": 60,
    "phase_performance": {"opening": {"accuracy": 80.0}, "middlegame": {"accuracy": 50.0}},
    "behavior_patterns": {"counts": {"impulse_move": 2}},
}


class _Rows:
    def __init__(self, rows):
        self.rows = rows

    def sort(self, *_a, **_k):
        return self

    limit = sort

    async def to_list(self, length=None):
        return [dict(r) for r in self.rows]


class _Coll:
    """Rows with the few Mongo rules these paths rely on. No step waits
    between reading a row and changing it, as in the database itself."""

    def __init__(self, *rows):
        self.rows = [dict(r) for r in rows]

    def _hit(self, query):
        for row in self.rows:
            if all(isinstance(v, dict) or row.get(k) == v for k, v in query.items()):
                return row
        return None

    async def find_one(self, query, *_a, **_k):
        await asyncio.sleep(0)
        row = self._hit(query)
        return dict(row) if row else None

    def find(self, *_a, **_k):
        return _Rows(self.rows)

    async def count_documents(self, *_a, **_k):
        return 0

    async def update_one(self, query, update, upsert=False, **_k):
        await asyncio.sleep(0)
        row = self._hit(query)
        if row is None:
            if not upsert:
                return SimpleNamespace(modified_count=0, matched_count=0)
            row = {**query, **update.get("$setOnInsert", {})}
            self.rows.append(row)
        row.update(update.get("$set", {}))
        for key in update.get("$unset", {}):
            row.pop(key, None)
        return SimpleNamespace(modified_count=1, matched_count=1)

    async def insert_one(self, doc):
        self.rows.append(dict(doc))


class _Db:
    def __init__(self, **colls):
        self._colls = colls

    def __getattr__(self, name):
        return self._colls.setdefault(name, _Coll())

    __getitem__ = __getattr__


# ── once per game ────────────────────────────────────────────────────

def test_a_second_rebuild_does_not_count_the_game_again():
    db = _Db(game_analyses=_Coll({"game_id": "g1"}))

    async def twice():
        return [await habits.count_game_once(db, "asha", "g1", REPORT) for _ in range(2)]

    assert asyncio.run(twice()) == [True, False]
    profile, = db.player_profiles.rows
    assert profile["habits_games"] == 1
    assert profile["phase_accuracy"] == {"opening": [80.0], "middlegame": [50.0]}
    assert profile["total_impulse_moves"] == 2


def test_two_requests_together_count_it_once():
    db = _Db(game_analyses=_Coll({"game_id": "g1", "habits_report": None}))

    async def together():
        return await asyncio.gather(
            *(habits.count_game_once(db, "asha", "g1", REPORT) for _ in range(5)))

    assert sorted(asyncio.run(together())) == [False] * 4 + [True]
    assert db.player_profiles.rows[0]["habits_games"] == 1


def test_a_game_counted_before_this_rule_is_not_counted_again():
    db = _Db(game_analyses=_Coll({"game_id": "g1", "habits_report": {"summary": "old"}}))
    assert asyncio.run(habits.count_game_once(db, "asha", "g1", REPORT)) is False
    assert db.player_profiles.rows == []


def test_it_writes_only_its_own_numbers():
    db = _Db(player_profiles=_Coll({
        "user_id": "asha", "games_analyzed": 20, "top_weaknesses": ["old"]}))
    real = db.player_profiles.update_one

    async def someone_else_saves_first(*args, **kwargs):
        db.player_profiles.rows[0]["top_weaknesses"] = ["new"]
        return await real(*args, **kwargs)

    db.player_profiles.update_one = someone_else_saves_first
    asyncio.run(habits.update_player_profile(db, "asha", REPORT))
    profile, = db.player_profiles.rows
    assert profile["top_weaknesses"] == ["new"]
    assert profile["games_analyzed"] == 20
    assert profile["habits_games"] == 21


# ── the page's own rebuild ───────────────────────────────────────────

CARD = {"move_number": 4, "move_san": "Nd4", "is_user_move": True,
        "caption": "new words", "severity": "good"}


def _open(monkeypatch, db, user_id, is_reviewer=False):
    """Open the game once and wait for the rebuild it starts."""
    seen = []

    async def builder(_pgn, _color, _moves, user, _db, **kwargs):
        seen.append({"user_id": user, **kwargs})
        return [CARD]

    monkeypatch.setattr(v5, "generate_game_decryption_v5", builder)
    monkeypatch.setattr(coach, "db", db)
    user = SimpleNamespace(user_id=user_id, is_reviewer=is_reviewer, role=None)

    async def go():
        answer = await coach.get_game_decryption_v5("g1", review_variant=None, user=user)
        await asyncio.gather(*(t for t in asyncio.all_tasks() if t is not asyncio.current_task()))
        return answer

    return asyncio.run(go()), seen


def _game_db():
    return _Db(
        games=_Coll({"game_id": "g1", "user_id": "asha", "pgn": "1. e4 *", "user_color": "white"}),
        game_analyses=_Coll({
            "game_id": "g1", "user_id": "asha", "decryption_v5_version": OLD,
            "decryption_v5_data": [{**CARD, "caption": "old words"}],
            "stockfish_analysis": {"move_evaluations": [
                {"move_number": 4, "move": "Nd4", "cp_loss": 0, "evaluation": "good"}]}}))


def test_each_new_card_version_leaves_the_count_alone(monkeypatch):
    db = _game_db()
    for _ in range(3):
        db.game_analyses.rows[0]["decryption_v5_version"] = OLD
        answer, seen = _open(monkeypatch, db, "asha")
        assert answer["status"] == "generating" and len(seen) == 1
    assert db.game_analyses.rows[0]["decryption_v5_data"] == [CARD]
    assert db.player_profiles.rows[0]["habits_games"] == 1


def test_a_reviewer_opens_it_and_it_is_still_the_student_s(monkeypatch):
    db = _game_db()
    _answer, (built,) = _open(monkeypatch, db, "rita", is_reviewer=True)
    assert built["user_id"] == "asha"
    assert built["persist_learning_side_effects"] is False
    assert built["allow_llm_polish"] is False
    assert [p["user_id"] for p in db.player_profiles.rows] == ["asha"]


# ── no model in a rebuild ────────────────────────────────────────────

@pytest.mark.parametrize("allowed", [True, False])
def test_no_polish_means_no_model_at_all(monkeypatch, allowed):
    from services import narrator_fallback

    asked = []
    monkeypatch.setattr(narrator_fallback, "needs_narrator", lambda *_a: True)
    monkeypatch.setattr(narrator_fallback, "narrate_why",
                        lambda **k: asked.append(k["move"]))
    cards = asyncio.run(v5.generate_game_decryption_v5(
        "1. f3 e5 2. g4 Qh4# 0-1", "white",
        [{"move_number": 1, "move": "f3", "cp_loss": 60, "evaluation": "inaccuracy",
          "best_move": "e4", "fen_before": "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
          "eval_before": 30, "eval_after": -30, "pv_after_best": ["e5"], "pv_after_played": ["e5"]},
         {"move_number": 2, "move": "g4", "cp_loss": 900, "evaluation": "blunder",
          "best_move": "d4", "fen_before": "rnbqkbnr/pppp1ppp/8/4p3/8/5P2/PPPPP1PP/RNBQKBNR w KQkq - 0 2",
          "eval_before": -30, "eval_after": -930, "pv_after_best": ["exd4"], "pv_after_played": ["Qh4#"]}],
        "asha", _Db(), game_id="g1", persist_learning_side_effects=False,
        allow_llm_polish=allowed))
    assert cards
    assert bool(asked) is allowed


# ── the admin page's rebuild ─────────────────────────────────────────

def test_the_admin_rebuild_keeps_hand_written_captions_and_counts_nothing(monkeypatch):
    db = _game_db()
    db.game_analyses.rows[0]["game_teaching_plan"] = {"plan": "old"}
    seen = []

    async def builder(*_args, **kwargs):
        seen.append(kwargs)
        return [CARD]

    monkeypatch.setattr(v5, "generate_game_decryption_v5", builder)
    monkeypatch.setattr(authoring, "db", db)
    asyncio.run(authoring.audit_endpoint(force_regen=True, user=None))
    (built,) = seen
    assert built["game_id"] == "g1"
    assert built["persist_learning_side_effects"] is False
    assert built["allow_llm_polish"] is False
    row, = db.game_analyses.rows
    assert row["decryption_v5_version"] == v5.V5_COACHING_VERSION
    assert "game_teaching_plan" not in row


# ── the story block ──────────────────────────────────────────────────

BLUNDER = {"move_number": 4, "move": "Nd4", "cp_loss": 400, "evaluation": "blunder",
           "best_move": "Nf3", "cognitive_gap": "piece_safety",
           "fen_before": "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"}


@pytest.mark.parametrize("version, cards, told", [
    (v5.V5_COACHING_VERSION, True, True),
    (OLD, True, False),
    (v5.V5_COACHING_VERSION, False, False),
])
def test_the_story_waits_for_the_cards_on_the_page(monkeypatch, version, cards, told):
    words = "Nd4 leaves the knight where a pawn can take it. Check the square first."
    db = _game_db()
    db.game_analyses.rows[0].update(
        decryption_v5_version=version,
        decryption_v5_data=[{**CARD, "caption": words}] if cards else None,
        stockfish_analysis={"move_evaluations": [BLUNDER]})
    monkeypatch.setattr(games_route, "db", db)
    review = asyncio.run(games_route.get_game_coach_review(
        "g1", user=SimpleNamespace(user_id="asha", is_reviewer=False)))
    assert ("story" in review) is told
    assert ("where a pawn can take it" in str(review)) is told
