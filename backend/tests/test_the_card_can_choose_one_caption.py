"""The per-move captions carry what a card needs to choose ONE of them.

A game's review is a page: it shows every caption and the student reads down
it. A result card has room for one line, so whatever reads these captions has
to be able to rank them -- what each move cost, how the pipeline graded it,
and which one the game turned on.

Those three facts already sit on the stored record. This locks that they
reach the reader, that the turning move is the SAME move the game's own story
names (so a card and the page it opens are about one move, not two), and that
none of it costs a second read of a game_analyses document -- those run to
300 KB and a card is not worth one.
"""
import ast
import inspect
from pathlib import Path

import pytest

from routes import coach as coach_routes
from services.student_evidence import turning_move


ROUTE = Path(coach_routes.__file__)


def _handler_source() -> str:
    return inspect.getsource(coach_routes.get_per_move_captions)


# ───────────────────────── what every caption carries ─────────────────────────

def test_every_caption_carries_what_it_takes_to_rank_it():
    src = _handler_source()
    for field in ("cp_loss", "severity_word", "turned_the_game"):
        assert f'"{field}"' in src, f"{field} never reaches the reader"


def test_the_three_fields_ride_every_caption_however_its_text_was_written():
    """An LLM caption, a critical-moment override and a pipeline caption are
    three different paths through this handler. A card that could only rank
    one of them would quietly skip the others."""
    src = _handler_source()
    assert src.count("**choosing") == 3, (
        "every out_captions.append must spread the same choosing fields; "
        f"found {src.count('**choosing')} of 3"
    )


def test_the_grading_is_the_pipelines_own_word_not_a_number_we_invent():
    src = _handler_source()
    assert "caption_severity_word" in src


# ───────────────────── the same move the story names ─────────────────────

def test_the_turning_move_comes_from_the_shared_function():
    """Not a second opinion about which move mattered. The game's story calls
    services.student_evidence.turning_move; so does this."""
    src = _handler_source()
    assert "from services.student_evidence import turning_move" in src


def test_the_rows_are_relabelled_rather_than_the_shared_function_loosened():
    """The stored caption records say is_user_move; move evaluations say
    is_opponent_move. Bending the shared function to accept both would change
    what every other caller sees."""
    src = _handler_source()
    assert "is_opponent_move=not bool(r.get(\"is_user_move\"))" in src
    assert "def turning_move" not in src, "the handler must not define its own"


def _rows(*specs):
    """Caption records, the way the store holds them: both sides, is_user_move."""
    out = []
    for i, (mine, eval_before, cp_loss) in enumerate(specs):
        out.append({
            "move_number": i // 2 + 1,
            "move_san": f"m{i}",
            "is_user_move": mine,
            "eval_before": eval_before,
            "cp_loss": cp_loss,
        })
    return out


def test_relabelled_caption_rows_name_the_same_move_as_the_evaluations():
    """The two stores hold the same game under two field names. Feed the same
    game through both shapes and the answer must not move."""
    specs = [
        (True, 20, 0), (False, 20, 0),
        (True, 10, 0), (False, 10, 0),
        (True, 30, 900), (False, -880, 0),     # the move it turned on
        (True, -880, 0), (False, -880, 0),
    ]
    caption_rows = _rows(*specs)
    eval_rows = [
        {k: v for k, v in r.items() if k != "is_user_move"}
        | {"is_opponent_move": not r["is_user_move"]}
        for r in caption_rows
    ]
    relabelled = [
        dict(r, is_opponent_move=not bool(r.get("is_user_move"))) for r in caption_rows
    ]

    from_evals = turning_move(eval_rows, "white", "0-1")
    from_captions = turning_move(relabelled, "white", "0-1")

    assert from_evals is not None, "the fixture must have a turning move to compare"
    assert from_captions is not None
    assert from_evals["move_number"] == from_captions["move_number"]
    assert from_evals["cp_loss"] == from_captions["cp_loss"]


def test_without_relabelling_the_opponents_moves_are_read_as_the_students():
    """Why the relabelling exists at all: turning_move filters on
    is_opponent_move, and a record that lacks the key looks like a move of
    the student's. Left alone, the opponent's moves join the student's."""
    specs = [
        (True, 20, 0), (False, 20, 0),
        (True, 10, 0), (False, 10, 0),
        (True, 30, 900), (False, -880, 0),
        (True, -880, 0), (False, -880, 0),
    ]
    rows = _rows(*specs)
    naive = turning_move(rows, "white", "0-1")
    relabelled = turning_move(
        [dict(r, is_opponent_move=not bool(r.get("is_user_move"))) for r in rows],
        "white", "0-1",
    )
    assert naive != relabelled, (
        "if these agree the fixture no longer shows the hazard the "
        "relabelling guards against"
    )


def test_a_won_game_has_no_turning_move():
    """Only a lost game turned. A won game's card falls back to what cost
    the most, which is the picker's job, not this one's."""
    specs = [
        (True, 20, 0), (False, 20, 0),
        (True, 30, 900), (False, -880, 0),
        (True, -880, 0), (False, -880, 0),
    ]
    rows = [dict(r, is_opponent_move=not bool(r.get("is_user_move"))) for r in _rows(*specs)]
    assert turning_move(rows, "white", "1-0") is None


# ───────────────────────── what it must not cost ─────────────────────────

def _calls_in_handler(name_fragment: str) -> int:
    tree = ast.parse(ROUTE.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "get_per_move_captions":
            return sum(
                1 for n in ast.walk(node)
                if isinstance(n, ast.Call)
                and name_fragment in ast.unparse(n.func)
            )
    raise AssertionError("handler not found")


def test_one_read_of_game_analyses_and_no_more():
    """A 300 KB document per request is the thing this must never become.
    The turning move is computed from the records already in hand."""
    assert _calls_in_handler("db.game_analyses") == 1


def _handler_code() -> str:
    """The handler with its comments gone, so prose about a field cannot
    pass for a use of it."""
    tree = ast.parse(ROUTE.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "get_per_move_captions":
            body = [n for n in node.body if not (
                isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)
                and isinstance(n.value.value, str)
            )]
            return "\n".join(ast.unparse(n) for n in body)
    raise AssertionError("handler not found")


def test_the_turning_move_never_reaches_for_move_evaluations():
    assert "move_evaluations" not in _handler_code(), (
        "that field lives on the big document and would mean loading it"
    )


def test_a_missing_turning_move_is_not_an_error():
    """Most games do not have one. The handler must carry on and answer."""
    src = _handler_source()
    assert "except Exception" in src
    assert "turning_key = None" in src


def test_the_handler_still_parses_and_is_a_route():
    assert callable(coach_routes.get_per_move_captions)
    ast.parse(ROUTE.read_text(encoding="utf-8"))


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
