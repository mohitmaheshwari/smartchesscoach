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
backend/scripts/verify_tablebase.py. The path comes from
SYZYGY_TABLEBASE_PATH -- the variable docker-compose actually passes --
with CHESSGURU_SYZYGY accepted as an alias for a local checkout. There is
deliberately NO built-in default: this module used to fall back to
`C:/Users/MIISCO/chess-tools/syzygy/3-4-5`, a path that exists on one
developer's laptop and cannot exist in a Linux container, so
`tablebase_path()` returned None in production and all four detectors
abstained silently from the day they were written. A dev-machine default
turns a configuration bug into a "works on my machine" nobody can see.

Everything here returns None when no tablebase is reachable -- an endgame
detector must abstain loudly rather than report a silent zero, because an
abstention that reads as "no finding" makes every player look flawless.
`probeable_mates()` says WHICH of the four endings the installed files can
actually answer, because a partial install answers two of them and
abstains on two, and those are different facts.

DTZ, NOT DTM -- and measured, not assumed.
  * DTZ is in PLIES (half-moves). Verified: 40 of 40 sampled KQvK
    positions where White mates in one move probe dtz == 1. So a
    dtz of 11 is six of the mover's moves, not eleven.
  * For K+Q vs K, "|dtz| shrank" and "true distance to mate shrank" agree
    on 4000 of 4000 independent (position, move) pairs -- checked against
    an exact DTM table built by retrograde BFS over the whole 368,452
    position KQvK space (345,404 forced mates, longest 20 plies).
    See backend/scripts/verify_tablebase.py.
  * That result is for the PAWNLESS basic mates only, which is all these
    four detectors cover. Nothing here claims DTZ == DTM in general: with
    a pawn on the board a zeroing move is not mate and the two diverge.
  * `progress` is therefore a claim about getting closer to mate, and is
    sound for these endings. It is still not a move-perfect mate counter:
    it says "this move did not shorten the mate", never "the mate was
    exactly N and you took M".
"""

import os
from typing import Dict, Optional

import chess

try:
    import chess.syzygy
except ImportError:                                            # pragma: no cover
    chess.syzygy = None

__all__ = ["basic_mate_kind", "BASIC_MATES", "technique_of_move",
           "tablebase_path", "open_tablebase", "probeable_mates",
           "PATH_ENVS"]

#: In order. SYZYGY_TABLEBASE_PATH is what docker-compose passes (both the
#: `backend` and `analysis-worker` services); CHESSGURU_SYZYGY stays accepted
#: so a local checkout can point at its own copy without editing compose.
PATH_ENVS = ("SYZYGY_TABLEBASE_PATH", "CHESSGURU_SYZYGY")

# material signature of the winning side -> detector key
BASIC_MATES = {
    (chess.QUEEN,): "king_and_queen_mate",
    (chess.ROOK,): "king_and_rook_mate",
    (chess.BISHOP, chess.BISHOP): "two_bishop_mate",
    (chess.BISHOP, chess.KNIGHT): "bishop_and_knight_mate",
}


def tablebase_path() -> Optional[str]:
    """The first configured directory that exists, or None.

    No default. A missing variable and a wrong path both return None, which
    makes every detector abstain with a reason rather than invent one.
    """
    for env in PATH_ENVS:
        path = (os.environ.get(env) or "").strip()
        if path and os.path.isdir(path):
            return path
    return None


#: One representative position per basic mate, used to ask the installed
#: tables what they can actually answer. Each is a legal, winning position
#: for White with the exact material of that ending.
#: One legal position per ending, used to ask the installed files a question
#: they can only answer if the matching table is there.
#:
#: The defender must NOT be in check in these FENs. python-chess generates a
#: capture of an attacked enemy king (it does not treat that as illegal), and
#: probe_ab resolves captures before reading a table, so a probe from such a
#: position recurses into a table that cannot exist (KQv) and raises
#: MissingTableError -- which a capability reporter would read as "the table is
#: missing". Measured 2026-12-08: "8/8/8/4k3/8/8/4Q3/4K3 w" (Qe2 checking Ke5)
#: raised `did not find wdl table KQv` against a complete 3-4-5 install, while
#: the position below answers wdl=2 dtz=13 from the same directory.
#: _probe_board() enforces this with is_valid().
_PROBE_POSITIONS = {
    "king_and_queen_mate":     "8/8/8/4k3/8/8/8/4K2Q w - - 0 1",
    "king_and_rook_mate":      "8/8/8/4k3/8/8/8/4K2R w - - 0 1",
    "two_bishop_mate":         "8/8/8/4k3/8/8/8/2B1KB2 w - - 0 1",
    "bishop_and_knight_mate":  "8/8/8/4k3/8/8/8/2B1KN2 w - - 0 1",
}


def _probe_board(fen: str) -> chess.Board:
    """A probe position, or ValueError. Never a board that cannot be probed.

    These FENs are module constants, so an invalid one is a bug in this file,
    not a missing table. Raising here keeps that bug out of probeable_mates()'s
    answer, where it would look like an uninstalled ending.
    """
    board = chess.Board(fen)
    if not board.is_valid():
        raise ValueError(f"probe FEN is not a legal position: {fen} "
                         f"(status {board.status()!r})")
    return board


def probeable_mates() -> Dict[str, bool]:
    """Which of the four endings the INSTALLED files can answer.

    A partial Syzygy install is the normal case in this project -- production
    carries 16 of the 145 five-piece tables -- so "the tablebase is on" is not
    one fact but four. Call this rather than assuming; it probes rather than
    inspecting filenames, because a present-but-corrupt table is also a no.
    """
    out = {name: False for name in _PROBE_POSITIONS}
    tb = open_tablebase()
    if tb is None:
        return out
    try:
        for name, fen in _PROBE_POSITIONS.items():
            board = _probe_board(fen)          # a bad constant raises, not False
            try:
                out[name] = tb.probe_wdl(board) is not None
            except Exception:                                  # noqa: BLE001
                out[name] = False
    finally:
        try:
            tb.close()
        except Exception:                                      # noqa: BLE001
            pass
    return out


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
