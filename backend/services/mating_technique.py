"""Basic mating technique, adjudicated by tablebase rather than judged.

FOUR DETECTORS, ONE ORACLE. The catalogue asks whether a player can
deliver king and queen, king and rook, two bishops, and bishop and knight
against a bare king. Every one is the same question: with this material
on the board, does each move he plays still win, and does it get closer
to mate?

That is not a matter of opinion and needs no engine. Syzygy answers it
exactly: WDL says whether the position is still won, DTZ says how far
mate is. A move that keeps the win and shortens the distance is good
technique; a move that keeps the win and lengthens it is drift; a move
that throws the win away is the error these detectors exist to find.

INSTALL: five-piece Syzygy, 290 files, verified 9 of 9 probes by
backend/scripts/verify_tablebase.py. Path from CHESSGURU_SYZYGY, else the
default below. Everything here returns None when no tablebase is
reachable -- an endgame detector must abstain loudly rather than report a
silent zero, because an abstention that reads as "no finding" makes every
player look flawless.

DTZ, NOT DTM. Syzygy measures distance to zeroing (a capture or a pawn
move) under the fifty-move rule, not distance to mate. For these bare-king
endings with no pawns the two move together closely enough to tell
progress from drift, which is all these detectors claim. It is not a
move-perfect mate counter and is not presented as one.
"""

import os
from typing import Dict, Optional

import chess

try:
    import chess.syzygy
except ImportError:                                            # pragma: no cover
    chess.syzygy = None

__all__ = ["basic_mate_kind", "BASIC_MATES", "technique_of_move",
           "tablebase_path", "open_tablebase"]

DEFAULT_PATH = r"C:/Users/MIISCO/chess-tools/syzygy/3-4-5"

# material signature of the winning side -> detector key
BASIC_MATES = {
    (chess.QUEEN,): "king_and_queen_mate",
    (chess.ROOK,): "king_and_rook_mate",
    (chess.BISHOP, chess.BISHOP): "two_bishop_mate",
    (chess.BISHOP, chess.KNIGHT): "bishop_and_knight_mate",
}


def tablebase_path() -> Optional[str]:
    path = os.environ.get("CHESSGURU_SYZYGY", DEFAULT_PATH)
    return path if path and os.path.isdir(path) else None


def open_tablebase():
    """Caller owns the handle. None when the tables are not installed."""
    path = tablebase_path()
    if not path or chess.syzygy is None:
        return None
    try:
        return chess.syzygy.open_tablebase(path)
    except Exception:                                          # noqa: BLE001
        return None


def basic_mate_kind(board: chess.Board) -> Optional[str]:
    """Which basic mate is on the board, from material alone.

    Requires a bare king on one side and exactly the winning material on
    the other. Anything with a pawn is a different lesson and is not one
    of these four.
    """
    for winner in (chess.WHITE, chess.BLACK):
        loser = not winner
        if any(board.pieces(pt, loser) for pt in
               (chess.PAWN, chess.KNIGHT, chess.BISHOP, chess.ROOK,
                chess.QUEEN)):
            continue                      # the defender is not bare
        if board.pieces(chess.PAWN, winner):
            continue                      # pawns make it another ending
        men = []
        for pt in (chess.QUEEN, chess.ROOK, chess.BISHOP, chess.KNIGHT):
            men.extend([pt] * len(board.pieces(pt, winner)))
        key = tuple(sorted(men))
        for sig, name in BASIC_MATES.items():
            if tuple(sorted(sig)) == key:
                return name
    return None


def technique_of_move(board: chess.Board, played: chess.Move,
                      tb=None) -> Optional[Dict]:
    """What one move did to a basic mate the player was winning.

    Returns None when this is not one of the four endings, when the move
    is illegal, or when no tablebase is reachable -- the three cases where
    an answer would be invented rather than looked up. `abstained` says
    which, so a caller can tell "not applicable" from "could not check".
    """
    kind = basic_mate_kind(board)
    if kind is None:
        return None
    if played not in board.legal_moves:
        return None

    own_handle = tb is None
    tb = tb or open_tablebase()
    if tb is None:
        return {"kind": kind, "abstained": "no tablebase installed"}

    try:
        try:
            wdl_before = tb.probe_wdl(board)
            dtz_before = tb.probe_dtz(board)
        except (KeyError, Exception):                          # noqa: BLE001
            return {"kind": kind, "abstained": "position not in the tables"}

        if wdl_before is None or wdl_before <= 0:
            # not winning for the side to move; these detectors are about
            # converting a win, so there is nothing to convert
            return {"kind": kind, "abstained": "not a win for the mover"}

        after = board.copy(stack=False)
        after.push(played)
        if after.is_checkmate():
            return {"kind": kind, "abstained": None, "still_winning": True,
                    "mated": True, "progress": True,
                    "dtz_before": dtz_before, "dtz_after": 0}
        try:
            wdl_after = tb.probe_wdl(after)       # from the DEFENDER's view
            dtz_after = tb.probe_dtz(after)
        except (KeyError, Exception):                          # noqa: BLE001
            return {"kind": kind, "abstained": "position not in the tables"}

        # after the move it is the defender to move, so a win for the
        # mover reads as a loss for the side to move
        still_winning = wdl_after is not None and wdl_after < 0
        # DTZ after is from the defender's side and negative when losing;
        # its magnitude is the distance, so progress means it shrank
        # Progress is only meaningful while the win survives. A move that
        # throws it away lands on dtz 0, which compares as "closer" and
        # would read as good technique -- the exact opposite of the truth.
        if not still_winning:
            closer = None
        else:
            closer = (abs(dtz_after) < abs(dtz_before)) if (
                dtz_after is not None and dtz_before is not None) else None

        return {
            "kind": kind,
            "abstained": None,
            "mated": False,
            "still_winning": bool(still_winning),
            "threw_the_win": not still_winning,
            "progress": closer,
            "dtz_before": dtz_before,
            "dtz_after": dtz_after,
        }
    finally:
        if own_handle:
            try:
                tb.close()
            except Exception:                                  # noqa: BLE001
                pass
