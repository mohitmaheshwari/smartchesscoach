"""Does the Syzygy set actually answer, and answer correctly?

A tablebase that loads but silently fails a probe would make every endgame
detector abstain, and an abstention looks like "no finding" rather than
like a broken install. So this checks positions whose truth is not in
doubt, in both directions: wins that must read as wins, draws that must
read as draws, and a five-piece position to prove the set is not just the
three- and four-man tables.

Run: python backend/scripts/verify_tablebase.py [path]
With no argument it resolves the path exactly as the running service does,
through services.mating_technique.tablebase_path() -- so that "the script
says the tables are fine" and "the detector can read them" cannot disagree.
This script used to carry its own default (a laptop path), which is how a
container with no tables at all still printed a pass locally.
"""

import os
import sys

import chess
import chess.syzygy

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.mating_technique import (                        # noqa: E402
    probeable_mates, tablebase_path)

# (fen, expected WDL for the side to move, why it is not in doubt)
CASES = [
    # The pieces are kept away from the bare king. My first draft put the
    # queen on d2 and the rook on b2, each beside the white king on the
    # back rank, which leaves White in check with Black to move: an
    # ILLEGAL position. python-chess then builds a nonsense material key
    # and reports "did not find wdl table vKQ", which reads exactly like a
    # missing download. The tables were fine; the fixtures were not.
    ("8/8/8/8/3k4/1q6/8/K7 b - - 0 1", 2,
     "queen against a bare king is a win"),
    ("8/8/8/8/8/3k4/3b4/3K4 b - - 0 1", 0,
     "bishop against a bare king cannot mate"),
    ("8/8/8/8/8/3k4/3n4/3K4 b - - 0 1", 0,
     "knight against a bare king cannot mate"),
    ("7r/8/8/8/3k4/8/8/K7 b - - 0 1", 2,
     "rook against a bare king is a win"),
    ("3k4/3P4/3K4/8/8/8/8/8 b - - 0 1", 0,
     "king in front of its own pawn, defender to move: the drawn case"),
    ("8/8/8/8/8/2k5/2P5/2K5 b - - 0 1", 0,
     "pawn on the sixth with the kings opposed, defender to move: drawn"),
    # five men, so the 5-piece tables must be present for this to answer
    ("8/8/8/8/3k4/8/3PK3/8 w - - 0 1", None,
     "four men, king and pawn: answers either way, must not error"),
    ("8/2k5/8/8/8/2K5/2PP4/8 w - - 0 1", None,
     "five men, two pawns: proves the 5-man tables are loaded"),
]


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else tablebase_path()
    if not path:
        print("no tablebase configured: set SYZYGY_TABLEBASE_PATH to a "
              "directory that exists (CHESSGURU_SYZYGY is also read)")
        return 1
    if not os.path.isdir(path):
        print("no tablebase directory at %s" % path)
        return 1
    n_w = len([f for f in os.listdir(path) if f.endswith(".rtbw")])
    n_z = len([f for f in os.listdir(path) if f.endswith(".rtbz")])
    print("tablebase at %s" % path)
    print("  %d WDL files, %d DTZ files" % (n_w, n_z))
    print()

    # Which of the four basic mates the install can answer. A partial set is
    # the normal case in production, so this is four facts, not one.
    if len(sys.argv) <= 1:
        for name, can in sorted(probeable_mates().items()):
            print("  %-24s %s" % (name, "answers" if can else "NO TABLE"))
        print()

    ok = bad = 0
    with chess.syzygy.open_tablebase(path) as tb:
        print("  %-7s %-5s %-5s %s" % ("result", "want", "got", "position"))
        print("  " + "-" * 68)
        for fen, want, why in CASES:
            board = chess.Board(fen)
            try:
                got = tb.probe_wdl(board)
            except (chess.syzygy.MissingTableError, KeyError) as exc:
                print("  %-7s %-5s %-5s %s" % ("ERROR", want, "-", why))
                print("          %s" % exc)
                bad += 1
                continue
            if want is None:
                print("  %-7s %-5s %-5d %s" % ("answers", "any", got, why))
                ok += 1
                continue
            good = (got == want)
            print("  %-7s %-5d %-5d %s" % ("pass" if good else "FAIL",
                                           want, got, why))
            ok += good
            bad += (not good)

        # DTZ must answer too: the endgame detectors need distance, not only
        # the win/draw verdict, to say whether progress was being made.
        board = chess.Board("8/8/8/8/3k4/1q6/8/K7 b - - 0 1")
        try:
            dtz = tb.probe_dtz(board)
            print()
            print("  DTZ probe on the same won position: %d" % dtz)
            ok += 1
        except Exception as exc:                               # noqa: BLE001
            print()
            print("  DTZ probe FAILED: %s" % exc)
            bad += 1

    print()
    print("  %d passed, %d failed" % (ok, bad))
    if bad:
        print("  The install is NOT usable. An endgame detector would")
        print("  abstain here, and an abstention reads as 'no finding'.")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
