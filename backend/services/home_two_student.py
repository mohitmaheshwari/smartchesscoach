"""Home 2 about this student: one moment out of his newest game.

Mohit, through ad, 10 Dec: Home 2 was two written talks about strangers, and
it stayed that way while the AI letter was being built. It does not have to.
Progress 2 already finds the moments in a student's own games, so Home 2 shows
one of them: what I saw, the board, one question, one reply that teaches, then
a game.

Three rules this file keeps:
  - It is the newest game, because that is the one he remembers playing.
  - Progress 2 is the whole picture, so it leaves this moment out
    (`progress_two.story` skips it). The student never meets the same board
    twice in one evening.
  - No moment, no talk: the caller falls back to the written practice talk,
    which says whose games it is about.

Nothing here judges chess. The board, the move and the note are
`progress_two.moment`'s, every one of them read off the position; this file
adds the coach's habit to practise, which is keyed to what the detector said
and nothing finer.
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Any, Dict, List, Mapping, Optional

import chess

logger = logging.getLogger(__name__)

SURFACE = "home_2"
MINE = "mine"

# The habit behind the kind of mistake, not the mistake. One line, because it
# is said once and then he plays.
TEACH = {
    "piece_safety": "Before you let go of a piece, ask one thing: can anything "
                    "take it where it is going?",
    "missed_tactic": "When a move of yours forces an answer, look for the one "
                     "that hits two things at once.",
    "missed_fork": "When a move of yours forces an answer, look for the one "
                   "that hits two things at once.",
    "king_safety": "Before you go after their king, look at what is pointing "
                   "at yours.",
    "opponent_threats": "After their move, ask what it was for before you "
                        "carry on with your own plan.",
    "calculation_depth": "After the move you want to play, ask what their best "
                         "answer is, and then what you would do about it.",
    "tactical_oversight": "After the move you want to play, ask what their best "
                          "answer is, and then what you would do about it.",
    "piece_activity": "When a piece has nothing to do, give it a job before "
                      "you start anything else.",
    "pawn_structure": "A pawn cannot come back. Before you push one, look at "
                      "the squares it stops guarding.",
    "opening_knowledge": "Early on, get your pieces out and your king safe "
                         "before you go hunting.",
    "endgame_technique": "With few pieces left your king is a piece. Walk it "
                         "forward before the pawns run.",
}
GENERAL_TEACH = "Before each move, ask what they can do to you next."

# The three answers, and what the coach says back first. Short: the teaching
# line is the point, and this only shows it was heard.
CHOICES = [
    {"id": "plan", "label": "I had a plan"},
    {"id": "missed", "label": "I did not see it"},
    {"id": "unsure", "label": "I am not sure"},
]
HEARD = {
    "plan": "A plan is the right thing to have.",
    "missed": "That happens to all of us.",
    "unsure": "That is a fair answer.",
}
HEARD_TYPED = "Thank you. That tells me more than the move does."

ASK = "s1q"
PLAY = "s1p"


def _after(one: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The position the student left behind, and the move that made it."""
    uci = str(((one.get("played") or {}).get("uci")) or "")
    try:
        board = chess.Board(str(one.get("fen")))
        played = chess.Move.from_uci(uci)
        if played not in board.legal_moves:
            return None
        board.push(played)
    except (ValueError, TypeError):
        return None
    return {"fen": board.fen(), "last_move": [uci[:2], uci[2:4]]}


def turns_for(one: Mapping[str, Any]) -> Optional[List[Dict[str, Any]]]:
    """What the coach opens with. None when the board cannot be read."""
    after = _after(one)
    san = ((one.get("played") or {}).get("san")) or ""
    if not after or not san:
        return None
    when = one.get("when")
    return [
        {"id": "s0", "kind": "say", "lines": [
            f"I have just been through your game on {when}." if when
            else "I have just been through your newest game.",
            "One moment in it is worth a minute of yours.",
        ]},
        {"id": "s1", "kind": "moment",
         "fen": after["fen"],
         "orientation": "black" if one.get("orientation") == "black" else "white",
         "last_move": after["last_move"],
         "note": one.get("note") or "",
         "href": one.get("href") or None},
        {"id": ASK, "kind": "ask",
         "text": f"When you played {san}, what were you looking at?",
         "input": "choice",
         "choices": [dict(one) for one in CHOICES]},
    ]


def _label(choice: str) -> str:
    return next((one["label"] for one in CHOICES if one["id"] == choice), "")


def reply_turns(one: Optional[Mapping[str, Any]], choice: str, said: str) -> List[Dict[str, Any]]:
    """What he said, then the one reply that teaches, then a game.

    His own answer comes back first and in his own words, the way the written
    talks do it (`home_talk.answer`): the page reads it as the line between
    what has been said and what is still open.
    """
    heard = HEARD_TYPED if said else HEARD.get(choice, HEARD["unsure"])
    teach = TEACH.get(str((one or {}).get("pattern") or ""), GENERAL_TEACH)
    # The note is already under the board, a finger's width above this. Said
    # again here it is the coach repeating himself (ad, 10 Dec).
    lines = [heard, teach]
    return [
        {"id": f"{ASK}:you", "kind": "student", "said": said or _label(choice) or "I am not sure"},
        {"id": "s1r", "kind": "say", "lines": lines},
        {"id": PLAY, "kind": "ask",
         "text": "Shall we put it to work?",
         "input": "choice",
         # And, once, where the rest of it is. Progress 2 is the whole
         # picture; this page is one moment out of one game (ad, 10 Dec).
         "choices": [
             {"id": "play", "label": "Play a game", "href": "/play-with-coach-2"},
             {"id": "whole", "label": "See what I think of your chess",
              "href": "/progress-2"},
         ]},
    ]


def conversation_id(one: Mapping[str, Any], today: Optional[date] = None) -> str:
    """The same id all day, so coming back to the tab does not start it again."""
    return ":".join([MINE, str(one.get("game_id") or ""), str(one.get("ply")),
                     (today or date.today()).isoformat()])


def is_mine(conversation_id_value: Any) -> bool:
    return str(conversation_id_value or "").startswith(MINE + ":")


def _said_of(conversation_id_value: Any) -> tuple:
    bits = str(conversation_id_value or "").split(":")
    return (bits[1] if len(bits) > 1 else "", bits[2] if len(bits) > 2 else "")


async def talk(db: Any, user_id: str) -> Optional[Dict[str, Any]]:
    """His own talk, or None when his games do not give one."""
    from services import progress_two

    try:
        one = await progress_two.newest_moment(db, user_id)
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("home_two_student: no moment for %s (%s)", user_id, str(exc)[:160])
        return None
    if not one:
        return None
    turns = turns_for(one)
    if not turns:
        return None
    return {"id": conversation_id(one), "mine": True, "turns": turns}


async def answer(db: Any, user_id: str, payload: Mapping[str, Any]) -> Dict[str, Any]:
    """What the coach says back. No turns means the talk is done for today."""
    from services import progress_two

    if str(payload.get("turn_id") or "") != ASK:
        return {"turns": []}
    game_id, ply = _said_of(payload.get("conversation_id"))
    one = None
    try:
        for found in await progress_two.read_moments(db, user_id, most=1, order="age"):
            if str(found.get("game_id")) == game_id and str(found.get("ply")) == ply:
                one = found
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("home_two_student: moment gone for %s (%s)", user_id, str(exc)[:160])
    return {"turns": reply_turns(one, str(payload.get("choice") or ""),
                                 str(payload.get("said") or "").strip())}
