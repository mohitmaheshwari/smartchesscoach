"""Home as a talk: what the coach says, and what it says back.

A talk is written beforehand: the opening turns, and for each thing the student
can answer, the replies. Every legal move on a board in a talk has its reply
already chosen with the engine, so nothing here judges chess while a student waits.

`start` is the turns shown first. `steps` maps a turn's id to its replies:
  moves    {reply name: [every move that gets it]}   (boards only)
  replies  {name or choice id: [first reply, second reply, ...]}
           "said" may name the reply used for typed words.
A reply is a list of turns. The second reply is for a second miss, and so on;
the last one repeats. A turn id may end in "~2" (the third look at that board), and its
first two letters say which board it is about.

Nothing is saved. Today the only talks are two written from public games, for the
test copy: `HOME_TALK_PRACTICE` picks one. Unset, as everywhere else, Home has no talk.
"""
import copy
import functools
import json
import os
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

import chess

FILE = Path(__file__).resolve().parent.parent / "data" / "home_talks_practice.json"
SETTING = "HOME_TALK_PRACTICE"


class CannotAnswer(ValueError):
    """The page is out of date, or the answer isn't one this turn can take."""


@functools.lru_cache(maxsize=1)
def _practice() -> Dict[str, Dict[str, Any]]:
    return {t["id"]: t for t in json.loads(FILE.read_text(encoding="utf-8"))["talks"]}


def _talk() -> Optional[Dict[str, Any]]:
    name = (os.environ.get(SETTING) or "").strip()
    return _practice().get(name) if name else None


def _split(turn_id: str) -> tuple:
    base, _, n = str(turn_id or "").partition("~")
    return base, (int(n) if n.isdigit() else 0)


def _numbered(turns: List[Dict[str, Any]], board: str, n: int) -> List[Dict[str, Any]]:
    """Give the turns about this board its number. The next board starts from nothing."""
    turns = copy.deepcopy(turns)
    for t in turns:
        if n and t["id"][:2] == board:
            t["id"] = f"{t['id']}~{n}"
    return turns


def for_home() -> Optional[Dict[str, Any]]:
    talk = _talk()
    if not talk:
        return None
    # The same id all day, so coming back to the tab doesn't start the talk again.
    return {"id": f"{talk['id']}:{date.today().isoformat()}", "sample_wording": bool(talk.get("sample_wording")),
            "turns": copy.deepcopy(talk["start"])}


def _find(talk: Mapping[str, Any], turn_id: str) -> Optional[Dict[str, Any]]:
    """A turn that may be answered, wherever in the talk it is written."""
    runs = [talk["start"]] + [run for step in talk["steps"].values()
                              for replies in step["replies"].values() if isinstance(replies, list) for run in replies]
    return next((t for run in runs for t in run if t["id"] == turn_id and ("input" in t)), None)


def _by_move(step: Mapping[str, Any], turn: Mapping[str, Any], move: str) -> tuple:
    board = chess.Board(turn["fen"])
    try:
        played = chess.Move.from_uci(move)
    except ValueError:
        raise CannotAnswer("that isn't a move")
    if played not in board.legal_moves:
        played = chess.Move(played.from_square, played.to_square, promotion=chess.QUEEN)
        if played not in board.legal_moves:
            raise CannotAnswer("that move can't be played here")
    for name, moves in step["moves"].items():
        if played.uci() in moves:
            return name, board.san(played)
    raise CannotAnswer("no reply is written for that move")


def answer(payload: Mapping[str, Any]) -> Dict[str, Any]:
    talk = _talk()
    if not talk or _split(str(payload.get("conversation_id")).partition(":")[0])[0] != talk["id"]:
        raise CannotAnswer("that talk is over")
    base, n = _split(payload.get("turn_id"))
    step, turn = talk["steps"].get(base), _find(talk, base)
    if not step or not turn:
        raise CannotAnswer("there is nothing to answer there")

    if payload.get("move") and "moves" in step:
        name, said = _by_move(step, turn, str(payload["move"]))
    elif payload.get("choice"):
        name = str(payload["choice"])
        said = next((c["label"] for c in turn.get("choices", []) if c["id"] == name), None)
    elif payload.get("said"):
        name, said = step["replies"].get("said"), str(payload["said"]).strip()[:300]
    else:
        name = said = None
    replies = step["replies"].get(name) if name else None
    if not isinstance(replies, list) or not said:
        raise CannotAnswer("that answer doesn't fit the question")

    reply = replies[min(n, len(replies) - 1)]
    if not reply:
        return {"turns": []}
    again = n + 1 if name == "again" or base in {t["id"] for t in reply} else n
    return {"turns": [{"id": f"{base}~{n}:you", "kind": "student", "said": said}] + _numbered(reply, base[:2], again)}
