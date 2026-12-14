"""The one checked reason a moment's move went wrong, in the review card's words.

The tester, 14 Dec 2026: Home 2 showed 24.Nxf1 and taught "look for the one
that hits two things at once", because the detector's label was a missed
tactic. Nothing on that board is a double attack. The review card for the same
move says, proved on the board, that Nxe4 was better: it takes the bishop on
e4 and comes out ahead.

So the lesson comes from the same place as the card: `card_reason.proved_reason`
over the stored engine lines, held over the whole line by the piece claims.
Home 2 and Progress 2 read it from here, so one move has one lesson, whichever
page shows it. When nothing is proved, nothing is claimed: the coach falls back
to a habit that says nothing about this board.
"""
from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence

import chess

logger = logging.getLogger(__name__)

# How many moves of the better line are shown: the move and the answers that
# make the point, not a dozen moves nobody reads.
LINE_SHOWN = 4

CHECK_HABIT = "Before you move, look at every check they get next."
PIECE_HABIT = ("Before you let go of a piece, ask one thing: can anything "
               "take it where it is going?")
CAPTURE_HABIT = ("Before each move, look at every capture you have, and see "
                 "which one leaves you ahead.")
OWN_CHECK_HABIT = "Before each move, look at every check you can give."
THREAT_HABIT = "Before each move, look for a move that threatens something of theirs."

_ARROW = {"green": "green", "blue": "blue"}       # anything else reads as theirs

_PROJECTION = {
    "_id": 0,
    "stockfish_analysis.move_evaluations.fen_before": 1,
    "stockfish_analysis.move_evaluations.move": 1,
    "stockfish_analysis.move_evaluations.best_move": 1,
    "stockfish_analysis.move_evaluations.pv_after_played": 1,
    "stockfish_analysis.move_evaluations.pv_after_best": 1,
    "stockfish_analysis.move_evaluations.is_opponent_move": 1,
}


def _same_position(a: Any, b: Any) -> bool:
    return (isinstance(a, str) and isinstance(b, str)
            and a.split(" ")[:4] == b.split(" ")[:4])


def _sentence(text: str) -> str:
    text = text.strip()
    if not text:
        return text
    text = text[0].upper() + text[1:]
    return text if text.endswith((".", "!", "?")) else text + "."


def _line(fen: str, sans: Sequence[str]) -> List[str]:
    """The moves that are legal in turn from `fen`, as far as they go."""
    out: List[str] = []
    try:
        board = chess.Board(fen)
        for san in sans:
            move = board.parse_san(str(san))
            out.append(board.san(move))
            board.push(move)
    except ValueError:
        pass
    return out


def _habit(board: chess.Board, reason: Mapping[str, Any], best: Optional[chess.Move],
           reply: Optional[chess.Move]) -> str:
    """The habit that would have found what this reason says, read off the
    board: what their answer did, or what the better move did."""
    if reason.get("played"):
        after = board.copy(stack=False)
        try:
            after.push(after.parse_san(reason["_played_san"]))
        except (ValueError, KeyError):
            return PIECE_HABIT
        if reply is not None and reply in after.legal_moves and after.gives_check(reply):
            return CHECK_HABIT
        return PIECE_HABIT
    if best is not None:
        if board.is_capture(best):
            return CAPTURE_HABIT
        if board.gives_check(best):
            return OWN_CHECK_HABIT
    return THREAT_HABIT


_SAN = re.compile(r"^(?:O-O(?:-O)?|[KQRBN]?[a-h]?[1-8]?x?[a-h][1-8](?:=[QRBN])?)[+#]?(?=\s|$)")
_TAKES = re.compile(r"^([KQRBN]?[a-h]?[1-8]?x?[a-h][1-8](?:=[QRBN])?[+#]?) takes your")


def _their_answer(board: chess.Board, after: chess.Board, reply: Optional[chess.Move],
                  san: str, text: str) -> str:
    """The card's sentence about their answer, said so it cannot be read as
    his. On the card it sits under his move; here it follows "When you
    played Nxe5", and "Nxe5 takes your knight on e5" read as his own Nxe5
    taking his own knight (coordinator, 15 Dec). The piece and the square
    are read off the board."""
    if reply is not None and reply in after.legal_moves and after.is_capture(reply) and _TAKES.match(text):
        mover = chess.piece_name(after.piece_type_at(reply.from_square))
        square = chess.square_name(reply.to_square)
        mine = after.piece_at(reply.to_square)
        played = board.parse_san(san)
        if board.is_capture(played) and reply.to_square == played.to_square:
            return f"After your {san}, their {mover} takes back on {square}."
        return (f"After your {san}, their {mover} takes your "
                f"{chess.piece_name(mine.piece_type)} on {square}.")
    if _SAN.match(text):
        return f"After your {san}, " + _sentence(text)
    return _sentence(text)


def reason_for(one: Mapping[str, Any], entry: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The proved reason for this moment's move, from its stored engine row.

    Pure: the board, the move and the stored lines, nothing else. None when
    the card's prover cannot stand behind a reason.
    """
    from services.card_reason import proved_reason

    fen = str(one.get("fen") or "")
    san = str(((one.get("played") or {}).get("san")) or "")
    best_san = entry.get("best_move")
    if not fen or not san or not best_san:
        return None
    played_line = list(entry.get("pv_after_played") or [])
    best_line = list(entry.get("pv_after_best") or [])
    try:
        reason = proved_reason(fen, san, best_san, played_line, best_line)
    except Exception as exc:                                   # noqa: BLE001
        logger.info("moment_reason: prover failed (%s)", str(exc)[:120])
        return None
    if not reason or not (reason.get("played") or reason.get("better")):
        return None
    board = chess.Board(fen)
    try:
        best = board.parse_san(str(best_san))
    except ValueError:
        return None
    after = board.copy(stack=False)
    try:
        after.push(after.parse_san(san))
        reply = after.parse_san(str(played_line[0])) if played_line else None
    except ValueError:
        reply = None
    if reason.get("played"):
        said = _their_answer(board, after, reply, san, str(reason["played"]))
        said += f" {board.san(best)} was better."  # allow-noncentral-caption
    else:
        # The card's own proved clause, said the way the card says it.
        said = f"{board.san(best)} was better. " + _sentence(str(reason["better"]))  # allow-noncentral-caption
    line = _line(fen, [board.san(best)] + best_line)[:LINE_SHOWN]
    arrows = [[a["from"], a["to"], _ARROW.get(str(a.get("color")), "red")]
              for a in reason.get("arrows") or []
              if isinstance(a, Mapping) and a.get("from") and a.get("to")]
    return {
        "kind": str(reason.get("kind") or ""),
        "said": said,
        "best_san": board.san(best),
        "best_uci": best.uci(),
        "line": line,
        "arrows": arrows,
        "habit": _habit(board, {**reason, "_played_san": san}, best, reply),
    }


async def attach(db: Any, moments: Sequence[Dict[str, Any]]) -> None:
    """Put each moment's proved reason on it, in place. One bounded read per
    game; a moment whose row cannot be found keeps no reason."""
    for one in moments:
        if one.get("mate") or not one.get("game_id"):
            continue
        try:
            doc = await db.game_analyses.find_one({"game_id": one["game_id"]}, _PROJECTION)
        except Exception as exc:                               # noqa: BLE001
            logger.warning("moment_reason: read failed (%s)", str(exc)[:120])
            continue
        rows = ((doc or {}).get("stockfish_analysis") or {}).get("move_evaluations") or []
        entry = next((m for m in rows if not m.get("is_opponent_move")
                      and _same_position(m.get("fen_before"), one.get("fen"))), None)
        found = reason_for(one, entry) if entry else None
        if found:
            one["reason"] = found


def lesson_board(one: Mapping[str, Any], turn_id: str) -> Optional[Dict[str, Any]]:
    """The position before his move, with the better move drawn and the line
    under it. None when there is no proved reason."""
    reason = (one or {}).get("reason") or None
    if not reason:
        return None
    line = reason.get("line") or []
    note = reason["said"]
    if len(line) > 1:
        note += " One way it goes: " + ", ".join(line) + "."
    # Only the better move: the board is the position BEFORE his move, and
    # their answer to his move drawn on it points at a piece not there yet.
    arrows = [[reason["best_uci"][:2], reason["best_uci"][2:4], "green"]]
    return {"id": turn_id, "kind": "moment", "replaces": "s1",
            "fen": one.get("fen"),
            "orientation": "black" if one.get("orientation") == "black" else "white",
            "arrows": arrows,
            "note": note,
            "href": one.get("href") or None}
