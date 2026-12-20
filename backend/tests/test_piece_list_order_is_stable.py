"""A list of pieces reads the same on every run.

R155: a review card read "costs you a bishop and a knight for a rook" on one run and "a knight and
a bishop" on the next (G-S04-10, move 22). Knight and bishop are worth the same, and the tie was
left to the order of a Python set, which changes with the process's hash seed. Each seed runs in
its own process here, since the seed is fixed when Python starts.
"""
import os
import subprocess
import sys
from pathlib import Path

from services.reasoning.differential import _pieces_phrase

BACKEND = Path(__file__).resolve().parent.parent

LISTS = [["knight", "bishop"], ["bishop", "knight"], ["bishop", "knight", "knight", "pawn"],
         ["pawn", "rook", "bishop", "knight"]]
PROBE = ("import json\nfrom services.reasoning.differential import _pieces_phrase\n"
         f"print(json.dumps([_pieces_phrase(x) for x in {LISTS!r}]))")


def test_the_same_pieces_read_the_same_under_every_hash_seed():
    seen = set()
    for seed in range(8):
        env = {**os.environ, "PYTHONHASHSEED": str(seed), "PYTHONPATH": str(BACKEND)}
        out = subprocess.run([sys.executable, "-c", PROBE], cwd=str(BACKEND), env=env,
                             capture_output=True, text=True, timeout=120)
        assert out.returncode == 0, out.stderr[-2000:]
        seen.add(out.stdout.strip().splitlines()[-1])
    assert len(seen) == 1, seen


def test_pieces_of_equal_worth_keep_the_order_they_were_taken_in():
    assert _pieces_phrase(["knight", "bishop"]) == "a knight and a bishop"
    assert _pieces_phrase(["bishop", "knight"]) == "a bishop and a knight"
    assert _pieces_phrase(["pawn", "rook", "bishop", "knight"]) == "a rook, a bishop, a knight and a pawn"
    assert _pieces_phrase(["bishop", "knight", "knight", "pawn"]) == "a bishop, two knights and a pawn"
