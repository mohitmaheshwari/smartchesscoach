"""Every line on a Games-list row names the same turning point.

Tester report, 15 Dec (galsanje 8d8b53b1): the row said "let it slip on
move 22", the story said "Winning until move 25" and the review opened on
move 25. 22.Nd2 was the biggest single drop, but the opponent missed the win
and White stood +2.5 again; 24.Nxf1 (+2.5 to -2.0) lost the game. And a
clean win (Gajapathi01 ad9c77c6) said "Solid win." then "There is a turning
point in this game worth looking at together."
"""
import asyncio

from routes.training_advanced import _build_lab_coaching, _generate_game_story
from services.student_evidence import deciding_move


def _row(n, color, move, before, cp_loss, opp=False):
    return {"move_number": n, "move": move, "eval_before": before,
            "cp_loss": cp_loss, "is_opponent_move": opp,
            "fen_before": f"fen-{n}-{'b' if opp else 'w'}", "best_move": "best"}


def _galsanje_like():
    """White, galsanje 8d8b53b1 (Stockfish d20 on the tester's moves, 15 Dec).

    22.Nd2 is the biggest single drop, but 22...Nxe3 gives it back; 24.Nxf1
    (+3.9 to -1.7) is the move after which he never stood level again."""
    rows = []
    for n in range(15, 22):
        rows += [_row(n, "w", "Nc3", 450, 10), _row(n, "b", "Nc6", 440, 0, opp=True)]
    rows += [
        _row(22, "w", "Nd2", 362, 584),            # the biggest single drop
        _row(22, "b", "Nxe3", 0, 359, opp=True),   # ...given straight back
        _row(23, "w", "Qe2", 340, 109),
        _row(23, "b", "Nxf1", 257, 0, opp=True),
        _row(24, "w", "Nxf1", 388, 556),           # this one decides
        _row(24, "b", "Qh4+", -140, 11, opp=True),
        _row(25, "w", "Qf2", -221, 20),
        _row(25, "b", "Qxf2+", -194, 6, opp=True),
        _row(26, "w", "Kxf2", -189, 1),
        _row(26, "b", "Ke7", -190, 1, opp=True),
        _row(27, "w", "Ng3", -171, 108),
    ]
    return rows


def _clean_win():
    rows = []
    for n in range(10, 40):
        rows += [_row(n, "w", "Re1", 150 + 10 * n, 20), _row(n, "b", "Kh8", 160 + 10 * n, 200, opp=True)]
    return rows


class _Empty:
    """Any collection, any query: nothing there."""
    def __getattr__(self, _):
        return self

    def __getitem__(self, _):
        return self

    def find(self, *a, **k):
        return self

    def sort(self, *a, **k):
        return self

    def limit(self, *a, **k):
        return self

    async def to_list(self, *a, **k):
        return []

    async def find_one(self, *a, **k):
        return None

    async def count_documents(self, *a, **k):
        return 0


def _row_for(game, evals):
    out = asyncio.run(_build_lab_coaching(
        _Empty(), "u1", [dict(game, cognitive_gaps=["piece_safety"])], {"piece_safety": 3}, {game["game_id"]: {"stockfish_analysis": {"move_evaluations": evals}}}))
    rows = [r for r in out.get("all_games") or [] if r.get("game_id") == game["game_id"]]
    assert rows, sorted(out)
    return rows[0]


def test_the_deciding_move_is_the_one_after_which_he_never_stood_level_again():
    assert deciding_move(_galsanje_like(), "white")["move_number"] == 24


def test_the_opponents_moves_are_never_his_turning_point():
    assert deciding_move(_clean_win(), "white") is None


def test_the_story_names_the_same_move():
    story = _generate_game_story(_galsanje_like(), "white", user_won=False, is_draw=False,
                                 was_winning=True, max_advantage=260, blunders=2, mistakes=0,
                                 accuracy=70, brilliant_count=0)
    assert "move 24" in story, story
    assert "move 25" not in story and "move 22" not in story, story


def test_every_line_on_the_lost_row_names_move_24():
    game = {"game_id": "g1", "user_color": "white", "result": "L", "was_winning": True,
            "blunders": 2, "mistakes": 0}
    row = _row_for(game, _galsanje_like())
    assert row["critical_move"] == 24
    assert row["critical_played"] == "Nxf1"
    assert "move 24" in row["coach_take"], row["coach_take"]


def test_a_win_with_no_deciding_move_has_no_turning_point():
    game = {"game_id": "g2", "user_color": "white", "result": "W", "was_winning": True,
            "blunders": 0, "mistakes": 1}
    row = _row_for(game, _clean_win())
    assert row["critical_move"] is None
    assert "move" not in row["coach_take"], row["coach_take"]


def test_a_win_on_the_clock_from_a_lost_position_has_no_turning_point():
    """Same moves as the lost game (he fell to lost at move 24), but he won
    on time: the row must not say "There is a turning point in this game",
    nor name a move in "Won despite a wobble" (R154; 8 local won games)."""
    assert deciding_move(_galsanje_like(), "white")["move_number"] == 24
    game = {"game_id": "g3", "user_color": "white", "result": "W", "was_winning": True,
            "blunders": 2, "mistakes": 0}
    row = _row_for(game, _galsanje_like())
    assert row["critical_move"] is None
    assert row["critical_fen"] is None
    assert "move" not in row["coach_take"], row["coach_take"]
