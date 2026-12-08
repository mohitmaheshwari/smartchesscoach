"""The graded motif page (/training/pattern/{motif}) serves own games, then
proven community positions, then Lichess -- never a solved puzzle, never an
answer field. Pure logic: no Mongo, no engine.
"""
import asyncio
import os
import sys
from types import SimpleNamespace

import chess
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.coaching_puzzle_service import CoachingPuzzleService  # noqa: E402

# A real fork the verifier accepts (same fixture as test_motif_drill_contract).
FEN_BEFORE = "3q4/k6r/8/4N3/8/8/8/4K3 b - - 0 1"
BLUNDER, BEST, OPP_FORK = "Rh8", "Qd5", "Nf7"
_after = chess.Board(FEN_BEFORE)
_after.push_san(BLUNDER)
FEN_AFTER = _after.fen()

COMMUNITY_FEN = "6k1/8/8/8/8/8/8/R5K1 w - - 0 1"
LICHESS_FEN = "6k1/8/8/8/8/8/8/1R4K1 w - - 0 1"


def _own(game_id):
    return {
        "fen": FEN_AFTER, "fen_before": FEN_BEFORE, "fen_after": FEN_AFTER,
        "solution": BEST, "user_blunder_move": BLUNDER, "opp_creates_motif": OPP_FORK,
        "provenance": "exact", "game_id": game_id, "move_number": 21,
    }


def _route_setup(monkeypatch, solved):
    pytest.importorskip("bcrypt")
    from routes import player

    class _Profiles:
        async def find_one(self, query, projection=None):
            return {"motif_profile": {"fork": {
                "made_sound": 0, "made_tunnel": 0, "got": 2,
                "got_positions": [_own("g1"), _own("g2")],
            }}}

    async def resolve(db, puzzle_id, *, user_id=None):
        return {"fen": FEN_BEFORE, "best_move_san": BEST, "best_move_uci": "d8d5",
                "pv_after_played": ["Nf7", "Qd5", "Nxh8"]}

    async def solved_ids(self, user_id):
        return set(solved)

    async def community(self, user_id, motif, limit, solved_ids, exclude_board_fens=None):
        assert chess.Board(FEN_BEFORE).board_fen() in exclude_board_fens
        return [{
            "puzzle_id": "c1", "source": "community", "position_fen": COMMUNITY_FEN,
            "fen": COMMUNITY_FEN, "solution_san": "Ra8+", "question": "There is a fork here. Find it.",
        }]

    async def lichess(self, user_id, weakness_pattern, rating_range, limit, solved_ids=None):
        assert weakness_pattern == "fork"
        return [
            {"puzzle_id": "lichess_abc", "source": "lichess", "fen": LICHESS_FEN,
             "solution": ["b1b8"], "solution_san": "Rb8+",
             "verified_admission": {"acceptable_moves_uci": ["b1b8"], "status": "generic"}},
            # Same board as the community row: must not be served twice.
            {"puzzle_id": "lichess_dup", "source": "lichess", "fen": COMMUNITY_FEN,
             "solution_san": "Ra8+"},
        ]

    async def rating(db, user_id):
        return 1200

    monkeypatch.setenv("VERIFIED_PUZZLE_ADMISSION_ENFORCED", "true")
    monkeypatch.setattr(player, "db", SimpleNamespace(player_profiles=_Profiles()))
    monkeypatch.setattr("services.verified_puzzle_runtime.resolve_verified_puzzle", resolve)
    monkeypatch.setattr(CoachingPuzzleService, "_get_solved_ids", solved_ids)
    monkeypatch.setattr(CoachingPuzzleService, "get_proven_motif_community_puzzles", community)
    monkeypatch.setattr(CoachingPuzzleService, "_get_lichess_puzzles", lichess)
    monkeypatch.setattr("services.rating_resolver.get_coaching_rating", rating)
    return player


def test_mix_serves_own_then_community_then_lichess_and_skips_solved(monkeypatch):
    player = _route_setup(monkeypatch, solved={"g1_m21"})
    result = asyncio.run(player.get_motif_drill(
        "fork", mix=True, user=SimpleNamespace(user_id="u1")))

    ids = [d["puzzle_id"] for d in result["drills"]]
    assert ids == ["g2_m21", "c1", "lichess_abc"], ids
    assert result["sources"] == {"own": 1, "community": 1, "lichess": 1}


def test_mix_payload_carries_no_answer(monkeypatch):
    player = _route_setup(monkeypatch, solved=set())
    result = asyncio.run(player.get_motif_drill(
        "fork", mix=True, user=SimpleNamespace(user_id="u1")))

    for drill in result["drills"]:
        assert drill["puzzle_id"] and drill["position_fen"]
        for private in ("solution", "solution_san", "best_move_san", "best_move_uci",
                        "pv_after_played"):
            assert private not in drill, (drill["puzzle_id"], private)
        assert "acceptable_moves_uci" not in (drill.get("verified_admission") or {})


def test_without_mix_the_study_page_payload_is_unchanged(monkeypatch):
    player = _route_setup(monkeypatch, solved={"g1_m21"})
    result = asyncio.run(player.get_motif_drill(
        "fork", user=SimpleNamespace(user_id="u1")))

    # Own rows only, solved not filtered, solution still sent (the study page
    # prints it).
    assert [d["puzzle_id"] for d in result["drills"]] == ["g1_m21", "g2_m21"]
    assert all(d["solution_san"] == BEST for d in result["drills"])


# ─── proven community fetcher ────────────────────────────────────────────────

class _Cursor:
    def __init__(self, rows):
        self.rows = rows

    def limit(self, n):
        return _Cursor(self.rows[:n])

    def __aiter__(self):
        self._it = iter(self.rows)
        return self

    async def __anext__(self):
        try:
            return next(self._it)
        except StopIteration:
            raise StopAsyncIteration


class _Coll:
    def __init__(self, rows):
        self.rows = rows
        self.queries = []

    def find(self, query, projection=None):
        self.queries.append(query)
        return _Cursor(list(self.rows))


def test_proven_community_keeps_only_rows_that_still_prove_the_motif(monkeypatch):
    fen_a = "6k1/8/8/8/8/8/8/R5K1 w - - 0 1"
    fen_b = "6k1/8/8/8/8/8/8/2R3K1 w - - 0 1"
    fen_c = "6k1/8/8/8/8/8/8/3R2K1 w - - 0 1"
    fen_d = "6k1/8/8/8/8/8/8/4R1K1 w - - 0 1"
    ctp = _Coll([
        {"position_id": "other_m1", "fen": fen_a, "source_user_id": "someone"},
        {"position_id": "solved_m1", "fen": fen_b, "source_user_id": "someone"},
        {"position_id": "stale_m1", "fen": fen_c, "source_user_id": "someone"},
        {"position_id": "mine_m1", "fen": fen_d, "source_user_id": "u1"},
    ])
    cp = _Coll([
        # Same board as other_m1 in the other collection: served once.
        {"_id": "oid1", "fen": fen_a, "shared_by": "someone"},
        # Solved under its {game}_m{move} id rather than its row id.
        {"_id": "oid2", "fen": "6k1/8/8/8/8/8/8/5RK1 w - - 0 1", "shared_by": "x",
         "source_game_id": "gX", "move_number": 9},
    ])
    db = {"community_training_positions": ctp, "community_puzzles": cp}

    async def resolve(_db, puzzle_id, *, user_id=None):
        detector = "shape:pin" if puzzle_id == "stale_m1" else "shape:skewer"
        fen = {"other_m1": fen_a, "stale_m1": fen_c, "mine_m1": fen_d}.get(puzzle_id, fen_a)
        return {"fen": fen, "best_move_san": "Ra8+",
                "verified_admission": {"detector_id": detector}}

    monkeypatch.setattr("services.verified_puzzle_runtime.resolve_verified_puzzle", resolve)
    service = CoachingPuzzleService(SimpleNamespace(**{}))
    service.db = db

    out = asyncio.run(service.get_proven_motif_community_puzzles(
        "u1", "skewer", limit=10, solved_ids={"solved_m1", "gX_m9"}))

    assert [p["puzzle_id"] for p in out] == ["mine_m1", "other_m1"]
    assert out[0]["source"] == "your_game" and out[1]["source"] == "community"
    assert all(p["question"] == "There is a skewer here. Find it." for p in out)
    assert ctp.queries[0]["verified_admission.detector_id"] == "shape:skewer"


def test_fork_matches_every_fork_shape(monkeypatch):
    ctp = _Coll([])
    service = CoachingPuzzleService(SimpleNamespace())
    service.db = {"community_training_positions": ctp, "community_puzzles": _Coll([])}
    asyncio.run(service.get_proven_motif_community_puzzles("u1", "fork", 4, set()))
    pattern = ctp.queries[0]["verified_admission.detector_id"]["$regex"]
    import re
    for shape in ("shape:knight_fork", "shape:queen_fork", "shape:pawn_fork"):
        assert re.match(pattern, shape)
    assert not re.match(pattern, "shape:free_piece")


# ─── Lichess solved ids in both spellings ────────────────────────────────────

def test_lichess_excludes_solved_ids_in_both_spellings():
    seen = {}

    class _Lichess:
        def find(self, query, projection=None):
            seen["query"] = query

            class _C:
                def sort(self, *a):
                    return self

                def limit(self, n):
                    return _Cursor([])
            return _C()

    service = CoachingPuzzleService(SimpleNamespace(lichess_puzzles=_Lichess()))
    asyncio.run(service._get_lichess_puzzles(
        "u1", "skewer", (1000, 1400), 5,
        solved_ids={"lichess_AAA", "lichess_puzzles:BBB", "g1_m3"}))
    assert set(seen["query"]["puzzle_id"]["$nin"]) == {"AAA", "BBB"}
