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


_PIECE = {chess.PAWN: "pawn", chess.KNIGHT: "knight", chess.BISHOP: "bishop", chess.ROOK: "rook",
          chess.QUEEN: "queen", chess.KING: "king"}
_WORTH = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 0}


def better_words(board: chess.Board, best: chess.Move, best_line: Sequence[str]) -> str:
    """ "<best> was better.", and when <best> is a capture they simply take back for the same
    value, that it is a trade (18 Dec, G-S11-02 23...Qxf2+ Kxf2: told only "Qxf2+ was better",
    which reads as winning their queen)."""
    san = board.san(best)
    words = f"{san} was better."  # allow-noncentral-caption
    if not board.is_capture(best) or not best_line:
        return words
    took = board.piece_type_at(best.to_square)
    mine = board.piece_type_at(best.from_square)
    after = board.copy(stack=False)
    after.push(best)
    try:
        reply = after.parse_san(str(best_line[0]))
    except ValueError:
        return words
    if took is None or reply.to_square != best.to_square or not after.is_capture(reply) \
            or abs(_WORTH[mine] - _WORTH[took]) > 1:
        return words
    what = (f"it trades {_PIECE[took]}s" if mine == took
            else f"it trades your {_PIECE[mine]} for their {_PIECE[took]}")
    return f"{san} was better: {what}, and {after.san(reply)} takes back."  # allow-noncentral-caption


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
    # "X was better" only when the engine's gap clears the bar every other surface uses for
    # naming a stronger move (fast_eval_service.MIN_NAMING_GAP_CP).
    from services.fast_eval_service import MIN_NAMING_GAP_CP
    gap = entry.get("cp_loss")
    if isinstance(gap, (int, float)) and gap < MIN_NAMING_GAP_CP:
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
    better = better_words(board, best, best_line)
    # What the better move itself does, proved: the reason when it is about
    # the better move, else the first better-move reason that holds. Empty
    # when none does, and then the talk does not name the better move bare.
    better_why = str(reason.get("better") or "")
    if not better_why:
        try:
            other = proved_reason(fen, san, best_san, played_line, best_line, only_better=True)
        except Exception as exc:                               # noqa: BLE001
            logger.info("moment_reason: better prover failed (%s)", str(exc)[:120])
            other = None
        better_why = str((other or {}).get("better") or "")
    habit = _habit(board, {**reason, "_played_san": san}, best, reply)
    their = ""
    if reason.get("played"):
        their = said = _their_answer(board, after, reply, san, str(reason["played"]))
        # The better move with what it does, or the habit when nothing about
        # it is proved: never a bare "Bg5 was better." under the board (22 Dec).
        said += " " + (better_sentence(san=board.san(best), words=better, why=better_why) or habit)
    else:
        # The card's own proved clause, said the way the card says it.
        said = f"{better} " + _sentence(str(reason["better"]))
    line = _line(fen, [board.san(best)] + best_line)[:LINE_SHOWN]
    arrows = [[a["from"], a["to"], _ARROW.get(str(a.get("color")), "red")]
              for a in reason.get("arrows") or []
              if isinstance(a, Mapping) and a.get("from") and a.get("to")]
    return {
        "kind": str(reason.get("kind") or ""),
        "said": said,
        # The sentence about their answer alone, so a talk can end the note
        # on its own one rule (home_two_student._lesson). "" for a reason
        # about the better move.
        "their_said": their,
        "best_san": board.san(best),
        "better_words": better,
        "better_why": better_why,
        "best_uci": best.uci(),
        "line": line,
        "arrows": arrows,
        "habit": habit,
    }


def better_sentence(*, san: str, words: str, why: str) -> str:
    """The better move said with what it does, or "": the trade said with its
    take-back (better_words), else "<san> was better: <proved clause>.". Never
    the move bare: named with nothing after it, it told him nothing (22 Dec)."""
    bare = f"{san} was better."  # allow-noncentral-caption
    if words and words != bare:
        return words
    why = str(why or "").strip().rstrip(".")
    return f"{san} was better: {why}." if san and why else ""  # allow-noncentral-caption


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
    # The proved sentence only. "One way it goes: Qxf2+, Kxf2, Bb4, a3." was a bare list of
    # moves (the 2 Oct rule) that never said Qxf2+ Kxf2 is only a trade (18 Dec, G-S11-02).
    note = reason["said"]
    # Only the better move: the board is the position BEFORE his move, and
    # their answer to his move drawn on it points at a piece not there yet.
    arrows = [[reason["best_uci"][:2], reason["best_uci"][2:4], "green"]]
    return {"id": turn_id, "kind": "moment", "replaces": "s1",
            "fen": one.get("fen"),
            "orientation": "black" if one.get("orientation") == "black" else "white",
            "arrows": arrows,
            "note": note,
            "href": one.get("href") or None}
