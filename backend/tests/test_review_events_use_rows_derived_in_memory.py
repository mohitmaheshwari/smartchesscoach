"""Review events are adapted only from observation rows derived in memory.

adapt_review_event refuses any row whose deriver_identity is not the running
code's (game_review_shadow_runtime.py, the quality-v2 identity check). That is
safe on deploy day only because no caller hands it a STORED move_observations
row: game_decryption_v5_service re-derives the game in memory with
derive_current_review_observations, and every row it makes carries the current
identity. A release that changes the deriver identity (a new dependency, a
detector change) then costs nothing on old games.

If a caller ever passed stored rows, every old game's review events would fail
closed from the deploy until the rebuild finished (checked 17 Dec for R148).
These tests keep it that way.
"""
from __future__ import annotations

import ast
from pathlib import Path

import chess

from services.game_review_shadow_runtime import (
    _has_current_deriver_identity,
    derive_current_review_observations,
)

BACKEND = Path(__file__).resolve().parents[1]
ADAPTER = "adapt_review_event"
SOURCE = "derive_current_review_observations"


def _callers():
    """(file, function node, call node) for every adapt_review_event call."""
    out = []
    for path in sorted(BACKEND.rglob("*.py")):
        rel = path.relative_to(BACKEND).as_posix()
        if rel.startswith(("tests/", ".venv/")) or "/site-packages/" in rel:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if ADAPTER not in text:
            continue
        tree = ast.parse(text)
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for node in ast.walk(fn):
                if isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", None)) == ADAPTER:
                    out.append((rel, fn, node))
    return out


def _assigned(fn, name):
    """Every value assigned to `name` inside the function."""
    values = []
    for node in ast.walk(fn):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == name:
                    values.append(node.value)
    return values


def _base_name(expr):
    """The variable an expression reads rows from: x, x.get(k), x[k], x.get(k) or {}."""
    while True:
        if isinstance(expr, ast.BoolOp):
            expr = expr.values[0]
        elif isinstance(expr, ast.Call) and isinstance(expr.func, ast.Attribute) and expr.func.attr == "get":
            expr = expr.func.value
        elif isinstance(expr, ast.Subscript):
            expr = expr.value
        else:
            break
    return expr.id if isinstance(expr, ast.Name) else None


def _comes_from_derivation(fn, expr, depth=0):
    name = _base_name(expr)
    if name is None or depth > 3:
        return False
    for value in _assigned(fn, name):
        if isinstance(value, ast.Call) and getattr(value.func, "id", getattr(value.func, "attr", None)) == SOURCE:
            return True
        if _comes_from_derivation(fn, value, depth + 1):
            return True
    return False


def test_there_is_a_caller_to_check():
    files = {rel for rel, _, _ in _callers()}
    assert "services/game_decryption_v5_service.py" in files


def test_every_caller_feeds_rows_derived_in_memory():
    bad = []
    for rel, fn, call in _callers():
        observation = next((k.value for k in call.keywords if k.arg == "observation"), None)
        if observation is None or not _comes_from_derivation(fn, observation):
            bad.append(f"{rel}:{call.lineno}")
    assert not bad, (
        "adapt_review_event must get rows from derive_current_review_observations, "
        f"not stored move_observations (they fail the identity check after a release): {bad}"
    )


def test_rows_derived_in_memory_pass_the_identity_check():
    # A hand-built game: Black's 3...Nf6 allows Qxf7#.
    board, mine, theirs = chess.Board(), [], []
    for i, san in enumerate("e4 e5 Bc4 Nc6 Qh5 Nf6 Qxf7#".split()):
        move = board.parse_san(san)
        fen = board.fen()
        board.push(move)
        blunder = san == "Nf6"
        row = {"move_number": i // 2 + 1, "move": san, "move_uci": move.uci(),
               "fen_before": fen, "fen_after": board.fen(),
               "eval_before": 30, "eval_after": 9000 if blunder else 30,
               "cp_loss": 900 if blunder else 0,
               "evaluation": "blunder" if blunder else "good",
               "is_opponent_move": i % 2 == 0,
               "best_move": "g6", "best_move_uci": "g7g6"}
        (theirs if i % 2 == 0 else mine).append(row)
    rows = derive_current_review_observations(
        game_id="g1", user_id="u1", user_color="black",
        pgn="1. e4 e5 2. Bc4 Nc6 3. Qh5 Nf6 4. Qxf7# 1-0",
        move_evaluations=mine, opponent_move_evaluations=theirs)
    assert rows
    assert all(_has_current_deriver_identity(row) for row in rows.values())
