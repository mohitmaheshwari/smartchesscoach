"""The praise talk: a good move from the student's new games, said back to them.

Coordinator, 14 Dec (approved): a student who played well hears about that move
instead of the miss after it. No new detector. A move qualifies only when:

  1. it is one of the stored good decisions (move_observations), from a game
     new since the last visit;
  2. the praise check every page already uses agrees it was good
     (objective_practice.engine_agrees_it_was_good: its own grade and the
     review card's grade are no fault, under half a pawn, not already lost,
     not a variant);
  3. the board says WHY it was good, with the same helpers Home 2's answers
     rest on (home_two_student._winners_on, _loose_before):
       punished_opponent_blunder  the move takes a piece that could be won
       responded_to_threat        a piece of theirs could win a piece of his,
                                  and after the move that piece is safe
     found_best_in_critical has nothing stored that says why, and
     kept_piece_safe only that they could not win the piece, so neither
     becomes a talk.

The topic the student is working on comes first. Every sentence is read off
the board or names the move; nothing here is written by a model.
"""
import logging
from typing import Any, Dict, List, Mapping, Optional, Sequence

import chess

from services.progress_two import COACH_PLATFORMS

logger = logging.getLogger(__name__)

# The topic each kind of praise belongs to (coaching_relationship topics).
TOPIC_OF = {
    # Taking a piece that could be won is one of missed_tactic's chances
    # (coaching_relationship._LESSONS_FOR: a free piece).
    "punished_opponent_blunder": "missed_tactic",
    # Keeping a piece they attacked from being won.
    "responded_to_threat": "piece_safety",
}
# The order when no kind matches the topic being worked on: the rarer first
# (one student, 8 Dec: punished 628 times, answered a threat 2,756).
KIND_ORDER = ("punished_opponent_blunder", "responded_to_threat")
# Praise for taking a piece they left: never in a game with the coach.
TAKES_THEIR_PIECE = ("punished_opponent_blunder",)
CANDIDATES = 8
NAMES = {chess.PAWN: "pawn", chess.KNIGHT: "knight", chess.BISHOP: "bishop",
         chess.ROOK: "rook", chess.QUEEN: "queen", chess.KING: "king"}

PROJECTION = {"_id": 0, "fen_before": 1, "move_san": 1, "move_uci": 1, "game_id": 1,
              "move_number": 1, "ply": 1, "execution_quality": 1, "cp_loss": 1}

ASK = "g1q"
FOLLOW = "g1q2"   # one follow-up when his words name nothing the board can check
CHOICES = [
    {"id": "praise_quick", "label": "Yes, straight away"},
    {"id": "praise_looked", "label": "I had to look for it"},
    {"id": "unsure", "label": "I am not sure"},
]
HEARD = {
    "praise_quick": "Good. Seeing it without having to hunt for it is what we are after.",
    "praise_looked": "Looking for it is the habit itself. That is how it becomes quick.",
    "unsure": "That is a fair answer.",
}


def habit_of(kind: str) -> str:
    """The one rule this praise is about, in the words a lesson already uses,
    so the game it opens works on the same thing (home_two_student._lesson_list)."""
    from services import home_two_student as h
    from services import moment_reason as mr

    if kind == "punished_opponent_blunder":
        return mr.CAPTURE_HABIT
    return h.TEACH["opponent_threats"]


def why_line(kind: str, fen: Any, uci: Any) -> Optional[str]:
    """Why the move was good, read off the board, or None when the board does
    not show it (then the move is not praised in a talk)."""
    from services import home_two_student as h

    try:
        board = chess.Board(str(fen))
        move = chess.Move.from_uci(str(uci or "").lower())
    except (ValueError, TypeError):
        return None
    if move not in board.legal_moves:
        return None
    san = board.san(move)
    if kind == "punished_opponent_blunder":
        if not board.is_capture(move) or board.is_en_passant(move) or not h._winners_on(board, move.to_square):
            return None
        taken = NAMES[board.piece_type_at(move.to_square)]
        return (f"They left their {taken} on {chess.square_name(move.to_square)} where it "
                f"could be won, and you took it with {san}.")
    if kind == "responded_to_threat":
        after = board.copy(stack=False)
        after.push(move)
        if after.is_checkmate():
            return None
        for square in h._loose_before(board):
            them = board.copy(stack=False)
            them.push(chess.Move.null())
            hitters = h._winners_on(them, square)
            if not hitters:
                continue
            now_on = move.to_square if square == move.from_square else square
            piece = after.piece_at(now_on)
            if piece is None or piece.color != board.turn or h._winners_on(after, now_on):
                continue
            return (f"Their {NAMES[board.piece_type_at(hitters[0])]} on "
                    f"{chess.square_name(hitters[0])} was attacking your "
                    f"{NAMES[board.piece_type_at(square)]} on {chess.square_name(square)}, "
                    f"and {san} kept it safe.")
    return None


async def _game(db, game_id: Any) -> Mapping[str, Any]:
    try:
        return await db.games.find_one({"game_id": game_id},
                                       {"_id": 0, "game_id": 1, "played_at_utc": 1,
                                        "user_color": 1, "platform": 1}) or {}
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("praise_talk: game unread (%s)", str(exc)[:120])
        return {}


async def _as_moment(db, kind: str, row: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """One good move as a talk can hold it, or None when it does not qualify."""
    from services.objective_practice import engine_agrees_it_was_good
    from services.progress_two import _day, _when

    if row.get("ply") is None or not row.get("game_id"):
        return None
    why = why_line(kind, row.get("fen_before"), row.get("move_uci"))
    if not why:
        return None
    game = await _game(db, row["game_id"])
    with_me = game.get("platform") in COACH_PLATFORMS
    if with_me and kind in TAKES_THEIR_PIECE:
        # The coach can leave a piece on purpose (trap lessons, bait), so
        # "they left it and you took it" may be untrue in a game with the
        # coach (coordinator, 14 Dec). Kept chances there are still praise.
        return None
    if not await engine_agrees_it_was_good(db, row):
        return None
    board = chess.Board(str(row["fen_before"]))
    move = chess.Move.from_uci(str(row["move_uci"]).lower())
    played_at = _when(game.get("played_at_utc"))
    when = _day(played_at)
    number = row.get("move_number")
    return {
        "praise": True, "kind": kind, "topic_key": TOPIC_OF[kind],
        "game_id": str(row["game_id"]), "ply": row.get("ply"), "move_number": number,
        "move_san": board.san(move),
        "fen": str(row["fen_before"]),
        "played": {"uci": move.uci(), "san": board.san(move)},
        "orientation": "white" if board.turn == chess.WHITE else "black",
        "why": why, "habit": habit_of(kind),
        "when": when, "with_me": with_me,
        # When it was played, so the talk can say "today" rather than a date.
        "played_at": played_at.isoformat() if played_at else None,
        "href": f"/game/{row['game_id']}" + (f"?move={number}" if number else ""),
    }


async def praise_moves(db, user_id: str, game_ids: Sequence[Any],
                       objective_key: Any = None, most: int = 2) -> List[Dict[str, Any]]:
    """Good moves from these games that the board and the engine both stand
    behind, the topic being worked on first. [] when there are none: silence
    beats praise nobody checked."""
    from services.coaching_relationship import same_topic
    from services.objective_practice import STRENGTH_KINDS

    ids = [g for g in game_ids or [] if g]
    if not ids:
        return []
    selectors = dict(STRENGTH_KINDS)
    order = sorted(KIND_ORDER, key=lambda k: (not same_topic(TOPIC_OF[k], objective_key),
                                              KIND_ORDER.index(k)))
    out: List[Dict[str, Any]] = []
    for kind in order:
        try:
            rows = await db.move_observations.find(
                {"user_id": user_id, "game_id": {"$in": ids},
                 "fen_before": {"$type": "string"}, **selectors[kind]},
                PROJECTION).sort("derived_at", -1).to_list(length=CANDIDATES)
        except Exception as exc:                               # noqa: BLE001
            logger.warning("praise_talk: observations unread (%s)", str(exc)[:120])
            return out
        for row in rows:
            found = await _as_moment(db, kind, row)
            if found:
                out.append(found)
                break
        if len(out) >= most:
            break
    return out


async def good_move_at(db, user_id: str, game_id: Any, ply: Any) -> Optional[Dict[str, Any]]:
    """The praised move again, read fresh (for the answer), or None."""
    from services.objective_practice import STRENGTH_KINDS

    selectors = dict(STRENGTH_KINDS)
    for kind in KIND_ORDER:
        try:
            ply_value = int(ply)
        except (TypeError, ValueError):
            ply_value = ply
        try:
            row = await db.move_observations.find_one(
                {"user_id": user_id, "game_id": game_id, "ply": ply_value,
                 "fen_before": {"$type": "string"}, **selectors[kind]}, PROJECTION)
        except Exception as exc:                               # noqa: BLE001
            logger.warning("praise_talk: move unread (%s)", str(exc)[:120])
            return None
        if row:
            return await _as_moment(db, kind, row)
    return None


def turns(one: Mapping[str, Any]) -> Optional[List[Dict[str, Any]]]:
    """What the coach opens with: the game, the board after the move, why it
    was good, and one question."""
    from services import home_two_student as h

    after = h._after(one)
    if not after or not one.get("why"):
        return None
    return [
        {"id": "s0", "kind": "say", "lines": [
            h.game_line(one),
            "There is a move in it I want you to see again.",
        ]},
        {"id": "s1", "kind": "moment", "fen": after["fen"],
         "orientation": one.get("orientation") or "white",
         "last_move": after["last_move"], "note": "", "href": one.get("href") or None},
        {"id": "g1", "kind": "say", "lines": [one["why"]]},
        {"id": ASK, "kind": "ask", "text": "Did you see it straight away?",
         "input": "choice", "choices": [dict(c) for c in CHOICES]},
    ]


def reply(one: Optional[Mapping[str, Any]], choice: str, said: str,
          turn_id: str = ASK) -> List[Dict[str, Any]]:
    """The answer to how he found it, then the rule and a game on it.

    His own words are read on the board (services/said_on_board), as on
    Home 2: before 14 Dec they got "Thank you. That tells me more than the
    move does." whatever they said (the Qd4 bug). Words with nothing to
    check get this talk's own question once more as choices, then are kept.
    """
    from services import home_two_student as h

    if not one:
        return []
    mine = h._you(turn_id, said or next((c["label"] for c in CHOICES if c["id"] == choice), "") or "I am not sure")
    if not said:
        return [mine] + h._then_a_game([HEARD.get(choice, HEARD["unsure"]), one.get("habit") or ""], one)

    from services.said_on_board import claim

    c = claim(str(one.get("fen") or ""), str((one.get("played") or {}).get("uci") or ""), said)
    code = c.get("code") or "unread"
    mine["read"] = code
    heard = h._said_line(code, c)
    if code == "considered":
        heard = f"So you were choosing between {c['said_move']} and {c['san']}."
    elif code in ("missed", "unsure"):
        heard = HEARD["unsure"]
    if not heard:
        if turn_id == ASK:
            return [mine, {"id": FOLLOW, "kind": "ask", "text": h.FOLLOW_ASK,
                           "input": "choice", "choices": [dict(c) for c in CHOICES]}]
        heard = h.KEPT
    return [mine] + h._then_a_game([heard, one.get("habit") or ""], one)
