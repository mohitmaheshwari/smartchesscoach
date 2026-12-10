"""Review cards made when a game is opened: once, in their own process, and
the student always gets at least the board and the moves."""
import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from services import review_cards as rc

PGN = "1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 *"



class Coll:
    """Just the Mongo this module uses: dotted reads, $lte/$exists/$or, $set/$unset."""

    def __init__(self, *docs):
        self.docs = list(docs)

    @staticmethod
    def _get(doc, path):
        for part in path.split("."):
            if not isinstance(doc, dict) or part not in doc:
                return None
            doc = doc[part]
        return doc

    def _match(self, doc, query):
        for key, want in query.items():
            if key == "$or":
                if not any(self._match(doc, q) for q in want):
                    return False
                continue
            have = self._get(doc, key)
            if isinstance(want, dict):
                if "$exists" in want and (have is not None) != want["$exists"]:
                    return False
                if "$lte" in want and not (have is not None and have <= want["$lte"]):
                    return False
            elif have != want:
                return False
        return True

    async def find_one(self, query, *a):
        return next((d for d in self.docs if self._match(d, query)), None)

    async def update_one(self, query, change):
        doc = await self.find_one(query)
        if doc is None:
            return SimpleNamespace(modified_count=0)
        for key, value in change.get("$set", {}).items():
            *parents, last = key.split(".")
            at = doc
            for part in parents:
                at = at.setdefault(part, {})
            at[last] = value
        for key in change.get("$unset", {}):
            doc.pop(key, None)
        return SimpleNamespace(modified_count=1)


def make_db(**analysis):
    return SimpleNamespace(
        game_analyses=Coll({"game_id": "g", "user_id": "owner", "stockfish_analysis": {
            "move_evaluations": [], "opponent_move_evaluations": []}, **analysis}),
        games=Coll({"game_id": "g", "user_id": "owner", "pgn": PGN, "user_color": "white"}),
        player_profiles=Coll(),
    )


@pytest.fixture
def builds(monkeypatch):
    """Stand in for the card process: what it was asked for, and what it says."""
    seen = SimpleNamespace(calls=[], result=True)

    async def run(_pool, fn, *args):
        seen.calls.append(args)
        await asyncio.sleep(0.01)
        if isinstance(seen.result, BaseException):
            raise seen.result
        return seen.result

    class Loop:
        run_in_executor = staticmethod(run)

    monkeypatch.setattr(rc, "_executor", lambda: None)
    monkeypatch.setattr(rc.asyncio, "get_running_loop", lambda: Loop)
    return seen


async def settle():
    while rc._running:
        await asyncio.gather(*list(rc._running))


def job(db):
    return db.game_analyses.docs[0].get(rc.JOB)


def test_two_clicks_at_once_build_once(builds):
    async def go():
        db = make_db()
        states = await asyncio.gather(*[rc.request_build(db, "g", formula="f") for _ in range(5)])
        await settle()
        return states
    assert asyncio.run(go()) == ["building"] * 5
    assert len(builds.calls) == 1


@pytest.mark.parametrize("result", [False, RuntimeError("boom"), rc.BrokenProcessPool(), asyncio.TimeoutError()])
def test_a_build_that_fails_says_so_and_can_be_tried_again(builds, result):
    async def go():
        db = make_db()
        builds.result = result
        await rc.request_build(db, "g", formula="f")
        await settle()
        assert job(db)["state"] == "failed"
        assert await rc.request_build(db, "g", formula="f") == "failed"  # not in a loop
        assert len(builds.calls) == 1
        job(db)["lease_until"] = datetime.now(timezone.utc) - timedelta(seconds=1)
        assert await rc.request_build(db, "g", formula="f") == "building"
        await settle()
    asyncio.run(go())
    assert len(builds.calls) == 2


def test_a_build_lost_to_a_restart_does_not_block_the_game(builds):
    async def go():
        db = make_db(**{rc.JOB: {"state": "building", "token": "gone",
                                 "lease_until": datetime.now(timezone.utc) - timedelta(seconds=1)}})
        await rc.request_build(db, "g", formula="f")
        await settle()
    asyncio.run(go())
    assert len(builds.calls) == 1


def fake_generator(monkeypatch, cards, plan=None, seen=None):
    import services.game_decryption_v5_service as v5

    async def generate(pgn, color, evals, user_id, db, **kw):
        if seen is not None:
            seen.update(kw, user_id=user_id)
        kw["game_teaching_plan_output"].update(plan or {})
        kw["concept_corrections"].setdefault("checked", [])
        return cards
    monkeypatch.setattr(v5, "generate_game_decryption_v5", generate)


def test_cards_and_plan_are_saved_together_for_the_games_owner(monkeypatch):
    seen = {}
    fake_generator(monkeypatch, [{"caption": "new"}], seen=seen)
    db = make_db(game_teaching_plan={"old": 1}, **{rc.JOB: {"token": "t"}})
    assert asyncio.run(rc.build_and_save(db, "g", "t", "f"))
    doc = db.game_analyses.docs[0]
    assert doc["decryption_v5_data"] == [{"caption": "new"}]
    assert "game_teaching_plan" not in doc  # the old plan does not survive new cards
    assert rc.JOB not in doc and doc[rc.BUILT_FOR]["formula"] == "f"
    assert seen["user_id"] == "owner"
    # A click changes no evidence and calls no model.
    assert seen["persist_learning_side_effects"] is False and seen["allow_llm_polish"] is False
    assert "candidate_evidence_builder" not in seen  # nor the engine


def test_a_build_that_lost_its_claim_saves_nothing(monkeypatch):
    fake_generator(monkeypatch, [{"caption": "late"}])
    db = make_db(decryption_v5_data=[{"caption": "kept"}], **{rc.JOB: {"token": "someone else"}})
    asyncio.run(rc.build_and_save(db, "g", "t", "f"))
    assert db.game_analyses.docs[0]["decryption_v5_data"] == [{"caption": "kept"}]


def test_saved_engine_answers_are_reused(monkeypatch):
    seen = {}
    saved = {"checked": [{"fen": "x", "san": "e4", "holds": True}]}
    fake_generator(monkeypatch, [{}], seen=seen)
    asyncio.run(rc.build_and_save(make_db(concept_corrections=saved, **{rc.JOB: {"token": "t"}}),
                                  "g", "t", "f"))
    assert seen["concept_corrections"] == saved


def test_saved_answers_mean_the_engine_is_not_started(monkeypatch):
    import chess
    import services.caption_concept_corrections as cc
    from services.game_decryption_v5_service import _verified_correction_lookup

    monkeypatch.setattr(cc, "verify_corrections", lambda *a, **k: pytest.fail("engine asked"))
    board = chess.Board()
    look = asyncio.run(_verified_correction_lookup(
        PGN, "white", [], {"checked": [{"fen": board.fen(), "san": "e4", "holds": True}]}))
    assert look(board, chess.Move.from_uci("e2e4"), chess.WHITE)
    assert not look(board, chess.Move.from_uci("d2d4"), chess.WHITE)


def test_the_moves_come_with_boards_and_the_scores_we_have():
    import chess
    board = chess.Board()
    evals = []
    for san, before, after in (("e4", 20, 30), ("Nf3", 25, 10)):
        evals.append({"fen_before": board.fen(), "eval_before": before, "eval_after": after})
        board.push_san(san)
        board.push_san("e5" if san == "e4" else "Nc6")
    rows = rc.skeleton_rows({"pgn": PGN, "user_color": "white"},
                            {"stockfish_analysis": {"move_evaluations": evals}})
    assert [(r["move_number"], r["move_san"], r["is_user_move"]) for r in rows] == [
        (1, "e4", True), (1, "e5", False), (2, "Nf3", True), (2, "Nc6", False), (3, "Bb5", True), (3, "a6", False)]
    assert (rows[0]["eval_before"], rows[0]["eval_after"]) == (20, 30)
    assert (rows[1]["eval_before"], rows[1]["eval_after"]) == (30, 25)  # between your scores
    assert rows[1]["fen_before"] == rows[0]["fen_after"]
    assert not any("severity" in r or "caption" in r for r in rows)  # nothing is claimed yet


@pytest.mark.parametrize("pgn", ["", None, "not chess"])
def test_a_game_without_moves_has_no_rows(pgn):
    assert rc.skeleton_rows({"pgn": pgn, "user_color": "white"}) == []
