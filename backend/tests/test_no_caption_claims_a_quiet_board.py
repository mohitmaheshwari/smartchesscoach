"""A caption may not tell a student the board is quiet unless it checked.

Play with Coach 2 said "No threats on the board." to the user tester on
2026-12-14 (report_2026-12-14.md, item 4) in

    3rk1nr/p4p2/5q2/4p2p/3nP1p1/N1P5/PP3PPP/R1BQ1RK1 w

where Black threatened 16...Nf3+ 17.gxf3 Rxd1 and wins the queen -- and
where White's own cxd4 wins a knight. The line was the `hint_for_user`
of R17's fallback variant, so it was printed whenever the coach's move
attacked nothing directly: "this move attacks nothing" was turned into
"there is nothing on the board", which is a different claim and one that
nothing had tested.

An absence is as much a claim as a presence. These tests do not ask for
the sentence to be true in some positions; they refuse an unchecked
absence anywhere in the coach-move captions, because the caption data
has no access to the position at all.
"""
import io
import json
import re
import sys
from pathlib import Path

import chess

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))

CAPTIONS = HERE / "data" / "captions"

# Sentences that tell the student nothing is going on. Each needs the
# opponent's checks, captures and tactics checked before it may be said.
QUIET_CLAIMS = re.compile(
    r"\bno (immediate )?(threats?|danger|tactics?)\b"
    r"|\bnothing (is )?(attacked|hanging|loose|going on)\b"
    r"|\byou(?:'| a)?re safe\b"
    r"|\bnothing to worry\b",
    re.I,
)


def strings_in(path):
    """Every piece of student-facing text in a caption file, with its key."""
    out = []

    def walk(node, where):
        if isinstance(node, dict):
            for k, v in node.items():
                walk(v, f"{where}.{k}")
        elif isinstance(node, list):
            for i, v in enumerate(node):
                walk(v, f"{where}[{i}]")
        elif isinstance(node, str):
            out.append((where, node))

    walk(json.load(io.open(path, encoding="utf-8")), path.name)
    return out


def test_no_coach_move_caption_says_the_board_is_quiet():
    said = [(where, text) for where, text in strings_in(CAPTIONS / "R17_coach_move.json")
            if QUIET_CLAIMS.search(text)]
    assert not said, "a caption claims a quiet board without checking it: " + str(said)


def test_the_rule_covers_every_caption_file():
    """The same sentence must not reappear in a sibling rule."""
    said = []
    for path in sorted(CAPTIONS.glob("*.json")):
        said += [(path.name, where, text) for where, text in strings_in(path)
                 if QUIET_CLAIMS.search(text)
                 # A glossary entry that DEFINES the check is not a claim.
                 and "glossary" not in where.lower()]
    assert not said, "unchecked quiet-board claims: " + str(said)


def test_the_position_that_caught_it_really_had_a_threat():
    """Keeps the evidence next to the rule: this is why the line was false."""
    board = chess.Board("3rk1nr/p4p2/5q2/4p2p/3nP1p1/N1P5/PP3PPP/R1BQ1RK1 w - - 0 1")
    black = board.copy()
    black.turn = chess.BLACK                       # what Black threatens next
    nf3 = black.parse_san("Nf3+")
    assert black.is_legal(nf3)
    black.push(nf3)
    assert black.is_check()
    # The only legal captures of the knight are by a pawn on g2, and then
    # the rook on d8 reaches the queen on d1 down an open file.
    black.push(black.parse_san("gxf3"))
    rxd1 = black.parse_san("Rxd1")
    assert black.piece_at(rxd1.to_square).piece_type == chess.QUEEN
    # And the student had their own capture: cxd4 wins the knight.
    assert board.is_legal(board.parse_san("cxd4"))
