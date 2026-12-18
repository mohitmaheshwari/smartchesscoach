"""The board plays what the coach says (docs/coach_session_engine_scope.md section 18).

Mohit, 2026-12-10, on 93caa134 move 11: the coach said "suppose you answered with g3 ...
Nxf4 would take it" and nothing moved. The writer gives each beat a line and how many of
its moves to show, beside the words, and nothing compared the two.

Here the words decide. Every move a beat names is found in the stop's own lines and
played when it is named, one at a time, the moves in between included. The writer's own
choice of line only settles which line a move belongs to when more than one has it. A
named move that no line can play, or that could mean two different moves, makes the stop
unplayable, and an unplayable stop is never shown.

Board rules only: no engine, no model, no database. It runs when a lesson is opened, so
lessons already saved need nothing rewritten.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

import chess

MOVE = re.compile(r"(?<![\w-])(?:O-O-O|O-O|[KQRBN][a-h]?[1-8]?x?[a-h][1-8]|[a-h]x[a-h][1-8](?:=[QRBN])?"
                  r"|[a-h][1-8](?:=[QRBN])?)(?![\w-])[+#]?")
_BARE = re.compile(r"^[a-h][1-8][+#]?$")
# A bare square is a pawn move ("you play e5") unless the words around it make it a place:
# "on e5", "your e5 pawn", "attacks e5".
# Also "ready for c2" and the second square of a list, "on g5 and e5" (re-rate 18 Dec: both held
# true lessons as moves no line plays).
_PLACE_BEFORE = re.compile(
    r"\b(?:on|to|at|from|onto|into|off|the|square|of|towards?|via|near|behind|around|"
    r"attack(?:s|ed|ing)?|hit(?:s|ting)?|control(?:s|led|ling)?|defend(?:s|ed|ing)?|guard(?:s|ed|ing)?|"
    r"protect(?:s|ed|ing)?|cover(?:s|ed|ing)?|watch(?:es|ed|ing)?|leave(?:s)?|left|reach(?:es|ed|ing)?|"
    r"ready\s+for|head(?:s|ed|ing)?\s+for|aim(?:s|ed|ing)?\s+for)"
    r"\s+(?:[a-h][1-8],?\s+(?:(?:and|or)\s+)?)*$", re.I)
_PLACE_AFTER = re.compile(r"^\s+(?:pawn|knight|bishop|rook|queen|king|square)s?\b", re.I)
# A move named as the one that is NOT played is not put on the board: "g3 instead of Nxe5",
# "why didn't you play Qxb2". It must still be a real move of the stop.
_NOT_PLAYED = re.compile(
    r"\b(?:instead of|rather than|better than|stronger than|worse than|than|without|unlike|"
    r"avoid(?:s|ed|ing)?|(?:did|do|does|would|could|can|should|must)\s*(?:not|n't|n’t)(?:\s+\w+){0,4}|"
    r"(?:didn|don|doesn|wouldn|couldn|shouldn|can|mustn)['’]t(?:\s+\w+){0,4}|can(?:no)?t(?:\s+\w+){0,4})"
    r"(?:\s+(?:playing|taking with|capturing with))?\s+$", re.I)


# "You played Nxf7", "they played Nh5": the move that really happened. "If you played Nxf7"
# and "had they played Nh5" are not.
_REALLY = re.compile(r"\b(?:you|they|he|she|white|black|opponent)\s+(?:(?:actually|really|just|then)\s+)?played\s+$",
                     re.I)
_SUPPOSED = re.compile(r"\b(?:if|suppose|supposing|imagine|had|whether|unless|say)\b", re.I)


class Unplayable(ValueError):
    """The board cannot play what this stop's words say."""


def bare(san: str) -> str:
    return (san or "").rstrip("+#")


def replay(fen: str, sans: List[str]) -> List[Dict[str, Any]]:
    """The line played by the rules: one {san, uci, fen} per move, up to the first move that is not legal."""
    board = chess.Board(fen)
    out: List[Dict[str, Any]] = []
    for san in sans:
        try:
            mv = board.parse_san(san)
        except ValueError:
            break
        if not mv:                   # a null move ("--") is not a move on the board
            break
        board.push(mv)
        out.append({"san": san, "uci": mv.uci(), "fen": board.fen()})
    return out


def moves_named(text: str) -> List[Dict[str, Any]]:
    """The moves a text names, in order: {san, at, end, played, really}. Squares are left out.

    really: the words say it was played in the game."""
    out = []
    for m in MOVE.finditer(text):
        before, after = text[:m.start()], text[m.end():]
        if _BARE.match(m.group(0)) and (_PLACE_BEFORE.search(before) or _PLACE_AFTER.search(after)):
            continue
        out.append({"san": bare(m.group(0)), "at": m.start(), "end": m.end(),
                    "played": not _NOT_PLAYED.search(before),
                    "really": bool(_REALLY.search(before))
                    and not _SUPPOSED.search(before[_sentence_start(text, m.start()):])})
    return out


def _sentence_start(text: str, at: int) -> int:
    ends = [m.end() for m in re.finditer(r"[.!?]['\"’”)]?\s+", text[:at])]
    return ends[-1] if ends else 0


def _shared(a: List[str], b: List[str]) -> int:
    n = 0
    while n < len(a) and n < len(b) and a[n] == b[n]:
        n += 1
    return n


class _Lines:
    """The stop's lines, replayed on the board."""

    def __init__(self, fen: str, lines: Dict[str, Dict[str, Any]]):
        self.moves: Dict[str, List[Dict[str, Any]]] = {}
        self.names: Dict[str, List[str]] = {}
        self.happened: List[str] = []
        for key, ln in lines.items():
            played = replay(fen, ln.get("moves") or [])
            if played:
                self.moves[key] = played
                self.names[key] = [bare(p["san"]) for p in played]
                if ln.get("happened"):
                    self.happened.append(key)

    def same(self, a: Optional[str], b: Optional[str]) -> bool:
        """One line is the other, or its beginning."""
        if a is None or b is None:
            return False
        x, y = self.names[a], self.names[b]
        return _shared(x, y) == min(len(x), len(y))

    def label(self, key: str, upto: int) -> str:
        """The line to name under the board: what really happened, while the board still shows that."""
        path = self.names[key][:upto]
        if key in self.happened:
            return key
        for h in self.happened:
            if self.names[h][:upto] == path:
                return h
        return key


class _Board:
    """Where the board is: `upto` moves of line `key` (key None: the stop position)."""

    def __init__(self, lines: _Lines):
        self.lines, self.key, self.upto = lines, None, 0

    def path(self) -> List[str]:
        return self.lines.names[self.key][:self.upto] if self.key else []

    def find(self, san: str, hint: Optional[str], here: bool, really: bool = False) -> Tuple[str, int]:
        """(line, how many of its moves are on the board once `san` has been played).

        hint: the line the writer chose. here: this beat has already moved the board.
        really: the words say it was played, so of several lines it is the one that happened."""
        L = self.lines
        # The next move of the line on the board, unless the writer has moved to another line.
        if self.key and L.names[self.key][self.upto:self.upto + 1] == [san] \
                and (here or hint is None or L.same(hint, self.key)):
            return self.key, self.upto + 1
        if hint is not None and san in L.names[hint]:
            names = L.names[hint]
            if L.same(hint, self.key):
                longer = hint if len(names) >= len(L.names[self.key]) else self.key
                if san in L.names[longer][:self.upto]:
                    return longer, self.upto                  # named again: it is already on the board
                return longer, L.names[longer].index(san, self.upto) + 1
            base = _shared(names, self.path())
            later = [i for i in range(base, len(names)) if names[i] == san]
            return hint, (later[0] if later else names.index(san)) + 1
        path = self.path()
        if san in path:
            return self.key, self.upto
        # No line chosen by the writer has it: it must mean one thing only.
        ways = {}
        for key, names in L.names.items():
            if san in names:
                i = names.index(san)
                ways.setdefault(tuple(names[:i + 1]), key)
        if really and len(ways) > 1:
            real = {w: k for w, k in ways.items()
                    if any(tuple(L.names[h][:len(w)]) == w for h in L.happened)}
            if len(real) == 1:
                ways = real
        if self.key and len(ways) > 1:
            on = {w: k for w, k in ways.items() if list(w[:len(path)]) == path}
            if len(on) == 1 and path:
                ways = on
        if path and len(ways) > 1:
            # "Suppose you play e4" with Rb1 g6 on the board means e4 instead of g6: the line
            # that shares the most of what is on the board, when only one does (G-S04-07 ply 28).
            most = max(_shared(list(w), path) for w in ways)
            near = {w: k for w, k in ways.items() if _shared(list(w), path) == most}
            if most and len(near) == 1:
                ways = near
        if not ways:
            raise Unplayable(f"{san} is in none of the lines")
        if len(ways) > 1:
            raise Unplayable(f"{san} could mean more than one line")
        (way, key), = ways.items()
        return key, len(way)

    def go(self, key: Optional[str], upto: int, at: int, between_at: int) -> List[Dict[str, Any]]:
        """The steps that take the board there: back to what the two lines share, then move by move."""
        L, out = self.lines, []
        target = L.names[key][:upto] if key else []
        base = _shared(target, self.path())
        if base < self.upto:
            out.append({"at": between_at, "back": base, "key": key})
        for i in range(base, upto):
            out.append({"at": at if i == upto - 1 else between_at, "i": i, "key": key})
        self.key, self.upto = key, upto
        return out


# The picker stores the better move as "stronger" or as "best" (picker.py: "stronger" when a
# human move is close to the engine's), and the writer may name either. writer.py reads one as
# the other when the stop has only the other; so does the board. G-S10-11 ply 21 was dropped for
# this: its beat said "stronger", the stop had only "best", and Nh6 was in two lines.
_SAME_LINE = {"stronger": "best", "best": "stronger"}


def _same_line(wanted: Optional[str], names: Dict[str, List[str]]) -> Optional[str]:
    if wanted in names or _SAME_LINE.get(wanted) not in names:
        return wanted
    return _SAME_LINE[wanted]


def board_steps(fen: str, lines: Dict[str, Dict[str, Any]], beats: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The beats with `steps`: what the board does while each is said.

    A step is {"at", "fen", "move", "line"}: when the words reach character `at` the board
    shows `fen`; `move` is [from, to], or None when the board goes back to an earlier
    position; `line` names the line under the board. `board` and `upto` are set to where
    the beat leaves the board. Raises Unplayable when a named move cannot be played."""
    L = _Lines(fen, lines)
    board = _Board(L)
    named = [moves_named(b.get("say") or "") for b in beats]
    everything = {s for names in L.names.values() for s in names}
    out: List[Dict[str, Any]] = []
    for n, beat in enumerate(beats):
        say, wanted = beat.get("say") or "", _same_line(beat.get("board"), L.names)
        hint = wanted if wanted in L.names and int(beat.get("upto") or 0) > 0 else None
        rows: List[Dict[str, Any]] = []
        for m in named[n]:
            if not m["played"] and m["san"] not in everything:
                raise Unplayable(f"{m['san']} is in none of the lines")
        # The first beat is the question: naming the capture it asks about plays nothing.
        mentions = [m for m in named[n] if m["played"]] if n else []
        if not n and any(m["san"] not in everything for m in named[n]):
            raise Unplayable(f"the question names a move that is in none of the lines: {say}")
        done = 0
        for m in mentions:
            key, upto = board.find(m["san"], hint, bool(rows), m["really"])
            between = max(done, _sentence_start(say, m["at"]))
            rows += board.go(key, upto, m["at"], between)
            done = m["end"]
        if n and not mentions:
            if hint is None and wanted == "position":
                rows += board.go(None, 0, 0, 0)
        if n and hint is not None and (not mentions or L.same(hint, board.key)):
            # The rest of the line the writer asked for ("after the trades ..."), stopping
            # before a move the next beat is about to name.
            key = hint if board.key is None or not L.same(hint, board.key) \
                or len(L.names[hint]) >= len(L.names[board.key]) else board.key
            stop_at = min(int(beat.get("upto") or 0), len(L.names[key]))
            have = board.upto if L.same(key, board.key) else 0
            nxt = beats[n + 1] if n + 1 < len(beats) else None
            if nxt is not None and (nxt.get("board") not in L.names or L.same(nxt.get("board"), key)):
                for m in named[n + 1]:
                    ahead = [i for i in range(have, len(L.names[key])) if L.names[key][i] == m["san"]]
                    if m["played"] and ahead:
                        stop_at = min(stop_at, ahead[0])
                        break
            if stop_at > have or not L.same(key, board.key):
                at = len(say) if mentions else 0
                rows += board.go(key, max(stop_at, have), at, at)
        steps = []
        for r in rows:
            key = r["key"]
            if "back" in r:
                k = r["back"]
                steps.append({"at": r["at"], "fen": L.moves[key][k - 1]["fen"] if k else fen, "move": None,
                              "line": L.label(key, k) if k else "position"})
            else:
                mv = L.moves[key][r["i"]]
                steps.append({"at": r["at"], "fen": mv["fen"], "move": [mv["uci"][:2], mv["uci"][2:4]],
                              "line": L.label(key, r["i"] + 1)})
        where = L.label(board.key, board.upto) if board.key and board.upto else "position"
        out.append({"say": say, "board": where, "upto": board.upto, "steps": steps})
    return out
