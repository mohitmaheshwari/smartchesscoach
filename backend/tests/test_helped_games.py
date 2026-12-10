"""A game where the coach named its threats is not proof the student sees them."""
import asyncio

from services import helped_games as hg
from services.pattern_decay_service import build_decay_games
from services.unified_pwc_coaching_2 import coach_threat_for_player

COACHED = {"pwc2": True, "experience_version": "unified_v1", "game_mode": "coach"}


def test_which_games_were_helped():
    assert hg.coach_named_threats(COACHED)
    assert not hg.coach_named_threats({**COACHED, "pwc2": False})
    assert not hg.coach_named_threats({**COACHED, "experience_version": "legacy"})
    assert not hg.coach_named_threats({**COACHED, "game_mode": "play"})
    assert not hg.coach_named_threats({**COACHED, "evidence_mode": "checkpoint_unassisted"})


def test_a_game_not_called_helped_never_named_a_threat():
    """The two tests of the same thing must not drift apart."""
    moved = {"status": "active", "current_fen": "rnb1k1nr/pppp1ppp/8/4p1q1/1b2P3/2N4N/PPPP1PPP/R1BQKB1R w KQkq - 0 1",
             "move_history": [{"by": "coach", "move": "Qg5", "uci": "d8g5",
                               "fen_before": "rnbqk1nr/pppp1ppp/8/4p3/1b2P3/2N4N/PPPP1PPP/R1BQKB1R b KQkq - 0 1"}]}
    for change in ({"experience_version": "legacy"}, {"game_mode": "play"},
                   {"evidence_mode": "checkpoint_unassisted"}):
        session = {**COACHED, **moved, **change}
        assert not hg.coach_named_threats(session)
        assert coach_threat_for_player(session) is None


class _Cursor(list):
    async def to_list(self, _n):
        return list(self)


class _Coll:
    def __init__(self, rows):
        self.rows, self.query = rows, None

    def find(self, query, _fields=None):
        self.query = query
        return _Cursor(self.rows)


def test_the_weak_spot_counter_leaves_helped_games_out():
    class db:
        games, game_analyses = _Coll([]), _Coll([])
    asyncio.run(build_decay_games(db, "u"))
    assert db.games.query["coach_helped"] == {"$ne": True}
