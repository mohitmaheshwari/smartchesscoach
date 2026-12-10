"""What the coach says is about the board the page is being sent.

The state read loads the game twice. When the coach's move landed between the
two, the page got the new board with nothing said about it.
"""

import asyncio
from types import SimpleNamespace

import chess

import routes.coach_play as play


def _game(sans):
    board, moves, decisions = chess.Board(), [], []
    for i, san in enumerate(sans):
        move, before = board.parse_san(san), board.fen()
        board.push(move)
        moves.append({"move": san, "uci": move.uci(), "by": "coach" if i % 2 else "player",
                      "fen_before": before})
        if not i % 2:
            decisions.append({"move_key": f"{i}:{move.uci()}", "move_quality": "good",
                              "eval_valid": True})
    return {"session_id": "s1", "user_id": "u", "pwc2": True, "status": "active",
            "experience_version": "unified_v1", "game_mode": "coach", "user_color": "white",
            "current_fen": board.fen(), "move_history": moves, "coaching_decisions": decisions}


def test_the_reply_that_landed_in_between_is_still_explained(monkeypatch):
    before, after = _game(["e4"]), _game(["e4", "e5"])
    reads = [before, after]

    class Sessions:
        async def find_one(self, *_a, **_k):
            return reads.pop(0) if len(reads) > 1 else reads[0]

    async def state(_db, _id):
        return {"session": dict(after), "current_fen": after["current_fen"]}

    import coach_play.coach_game_session as sessions
    monkeypatch.setattr(sessions, "get_session_state", state)
    monkeypatch.setattr(play, "db", SimpleNamespace(coach_sessions=Sessions()))
    out = asyncio.run(play.get_coach_play_state("s1", SimpleNamespace(user_id="u")))
    assert out["session"]["good_move"]["fen"] == after["current_fen"]
