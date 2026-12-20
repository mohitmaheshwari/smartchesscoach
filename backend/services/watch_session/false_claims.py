"""Chess claims in a Watch script that the stop's own lines prove false.

Rated 18 Dec (WATCH\\luna_rating.md): 9 of 120 stops shown to students said
something false, every one passed the Sonnet checker, and the code checks of
16 Dec held 1. Mohit: "Incorrect chess claims must never reach students."
Four kinds, each read off the board and the stop's stored lines only:

  trade_told_as_lost     "Qxf5 would take your bishop" where that capture is a
                         take-back, or is itself taken back: a trade. "took their
                         bishop" is the viewer winning a piece and is not judged
                         here unless it is called free.
  punish_not_proved      "missed the chance / could have punished" when the
                         punishing line does not end better for the punisher,
                         or the game had already followed it past the
                         punisher's first move.
  move_not_legal_there   "could have punished it with Qxe6+" when that move is
                         not legal after the move being punished.
  wrong_side             "When they leave a piece ..." about the viewer's own
                         piece ("here Nxc1 would take your bishop").

and, from same_piece.py (second held-out check, 20 Dec): a move said to attack or
win a piece it does not, or another piece than the one just named; and "your
opponent gets nothing back" about the side that did the taking.

Used by writer.code_checks (new scripts) and by view.playable_stops (scripts
already saved), so a stop written before these checks cannot show it either.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional, Tuple

import chess

SAN = r"(?:O-O-O|O-O|[KQRBN][a-h]?[1-8]?x?[a-h][1-8]|[a-h]x[a-h][1-8](?:=[QRBN])?|[a-h][1-8](?:=[QRBN])?)[+#]?"
SAN_RE = re.compile(r"\b" + SAN)
LEVEL = 50                       # writer.LEVEL: within this, a line ends "about level"

_SENT = re.compile(r"[^.!?]+[.!?]?")
_TAKES_YOUR = re.compile(r"\b(?:take|takes|taken|took|taking|captur\w*)\s+(?:your|their)\s+"
                         r"(?:pawn|knight|bishop|rook|queen)\b", re.I)
_TRADE_WORDS = re.compile(r"\b(?:trade[sd]?|take[sn]? (?:\w+ ){0,2}back|took (?:\w+ ){0,2}back|taking (?:\w+ ){0,2}back|"
                          r"gets? (?:\w+ ){0,3}back|got (?:\w+ ){0,3}back|in return|come out even|recaptur\w*|capture that answers|"
                          r"when (?:they|your opponent) (?:take|takes|capture|captures))\b", re.I)
# A capture told as a LOSS lesson, not narrated as one half of an exchange: the habit line, or
# a warning ("check whether ... can take it", "left where it can be taken", "for free").
_LOSS_FRAME = re.compile(r"\b(?:check (?:whether|if)|can be taken|left where|for free|free piece|"
                         r"would let|let \w+ take|piece-left|leaves? .{0,20}(?:to be taken|where))", re.I)
_CHANCE = re.compile(r"\bpunish\w*|\bmiss(?:ed|es|ing)?\s+(?:the |this |a |that |his |her |their |your )?"
                     r"(?:chance|punishment)|\b(?:gave|gives|give|giving)\s+(?:you|them|your opponent)\s+"
                     r"(?:a|the|this|that)\s+chance\b", re.I)
# "Your opponent answered Kg1, starting to punish it": what the facts say when the game followed the
# line and then left it. Nothing is said to be missed (held-out 20 Dec, k33, a good lesson held).
_STARTED = re.compile(r"\bstart(?:s|ed|ing)?\s+to\s+punish\b", re.I)
# Only "punished it with X": its position is known (after the punished move). "could have played X"
# is often inside a suppose-line, about a later position (sampled 18 Dec: 2 wrong holds).
_WITH_MOVE = re.compile(r"punish\w*[^.!?]*?\bwith\s+(" + SAN + ")", re.I)
_THEY_LEAVE = re.compile(r"^\s*when\s+(?:they|your opponent)\s+(?:leave|leaves|put|puts|hang|hangs|left)\b", re.I)


def _bare(san: str) -> str:
    return san.rstrip("+#")


def _lines(stop: Dict[str, Any]) -> List[Dict[str, Any]]:
    out = [b for b in stop.get("branches") or [] if b.get("line_san")]
    if (stop.get("trap") or {}).get("line_san"):
        out.append({"label": "trap", "line_san": stop["trap"]["line_san"]})
    return out


def _replay(fen: str, sans: List[str]) -> List[Tuple[chess.Board, chess.Move]]:
    """(board before the move, the move) for each move that replays; stops at the first that does not."""
    b, out = chess.Board(fen), []
    for san in sans:
        try:
            mv = b.parse_san(san)
        except ValueError:
            break
        out.append((b.copy(stack=False), mv))
        b.push(mv)
    return out


def _texts(ans: Dict[str, Any]) -> List[Tuple[Any, str]]:
    return [(i, b.get("say", "")) for i, b in enumerate(ans.get("beats") or [])] + [("remember", ans.get("remember", ""))]


VALUE = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 0}


def _worth(board: chess.Board, mv: chess.Move) -> int:
    if board.is_en_passant(mv):
        return 1
    p = board.piece_at(mv.to_square)
    return VALUE[p.piece_type] if p else 0


def _capture_is_a_trade(stop: Dict[str, Any], san: str) -> Optional[bool]:
    """True if every place `san` is played in the stop's lines is a take-back or is taken back;
    False if somewhere it simply wins the piece; None if it is in no line."""
    seen = []
    for line in _lines(stop):
        steps = _replay(stop["fen"], list(line["line_san"]))
        for i, (board, mv) in enumerate(steps):
            if _bare(board.san(mv)) != _bare(san) or not board.is_capture(mv):
                continue
            sq = mv.to_square
            took = _worth(board, mv)

            def even(other: Tuple[chess.Board, chess.Move]) -> bool:
                # One half of an exchange only when the other half wins about as much back:
                # Nd5 exd6 cxd6 is a bishop for a pawn, a loss, not a trade.
                ob, om = other
                return ob.is_capture(om) and om.to_square == sq and abs(_worth(ob, om) - took) <= 1
            before = i > 0 and even(steps[i - 1])
            first_takes_back = i == 0 and line.get("takes_back_on") == chess.square_name(sq)
            after = i + 1 < len(steps) and even(steps[i + 1])
            seen.append(bool(before or first_takes_back or after))
    if not seen:
        return None
    return all(seen)


def _piece_captures_are_trades(stop: Dict[str, Any], lines: List[Dict[str, Any]], color: chess.Color,
                               ptype: int) -> Optional[bool]:
    """True if `color`'s `ptype` is taken somewhere in `lines` and every such capture is one half of
    an even exchange (taken back, about as much won back); False if one is simply lost; None if
    that piece is taken nowhere."""
    seen = []
    for line in lines:
        steps = _replay(stop["fen"], list(line.get("line_san") or []))
        for i, (board, mv) in enumerate(steps):
            p = board.piece_at(mv.to_square)
            if not board.is_capture(mv) or p is None or p.color != color or p.piece_type != ptype:
                continue
            took = _worth(board, mv)
            nxt = steps[i + 1] if i + 1 < len(steps) else None
            seen.append(bool(nxt and nxt[0].is_capture(nxt[1]) and nxt[1].to_square == mv.to_square
                             and abs(_worth(*nxt) - took) <= 1))
    if not seen:
        return None
    return all(seen)


_LEFT_PIECE = re.compile(r"\b(your|their)\s+(pawn|knight|bishop|rook|queen)\b", re.I)
_PTYPE = {"pawn": chess.PAWN, "knight": chess.KNIGHT, "bishop": chess.BISHOP, "rook": chess.ROOK,
          "queen": chess.QUEEN}


def _beat_lines(stop: Dict[str, Any], ans: Dict[str, Any], where: Any) -> List[Dict[str, Any]]:
    """The line a beat is shown on; every line for the remember line or a beat on the position."""
    every = _lines(stop)
    if not isinstance(where, int):
        return every
    board = ((ans.get("beats") or [])[where] or {}).get("board")
    for b in stop.get("branches") or []:
        if b.get("line_san") and (b.get("label") == board or board in (b.get("also") or [])):
            return [b]
    if board == "trap" and (stop.get("trap") or {}).get("line_san"):
        return [{"label": "trap", "line_san": stop["trap"]["line_san"]}]
    return every


def _names_a_legal_move(board: chess.Board, token: str) -> bool:
    """`token` is a legal move here, written as the board writes it. parse_san ignores a wrong
    "+": on 18 Dec "could have punished it with Qxe6+" passed because a quiet Qxe6 was legal
    there, while the line's Qxe6+ only comes two moves later."""
    names = {board.san(mv) for mv in board.legal_moves}
    return token in names or (token[-1:] not in "+#" and any(_bare(n) == token for n in names))


def _other_half(stop: Dict[str, Any], san: str) -> Optional[str]:
    """The capture on the same square just before or just after `san` in a line, if any."""
    for line in _lines(stop):
        steps = _replay(stop["fen"], list(line["line_san"]))
        for i, (board, mv) in enumerate(steps):
            if _bare(board.san(mv)) != _bare(san):
                continue
            for j in (i - 1, i + 1):
                if 0 <= j < len(steps) and steps[j][0].is_capture(steps[j][1]) and steps[j][1].to_square == mv.to_square:
                    return steps[j][0].san(steps[j][1])
    return None


def _shared(a: List[str], b: List[str]) -> int:
    n = 0
    for x, y in zip(a, b):
        if _bare(x) != _bare(y):
            break
        n += 1
    return n


def _wins_nothing(missed: Dict[str, Any]) -> bool:
    """A chance is something to win: material for the punisher, or a mate the punisher gives.
    Re-rate 18 Dec: 4 of 4 invented stops still shown called a better-looking line "the chance"
    though it won nothing. The punisher is the side that did NOT play the missed line's first move.
    A line saved without the material count is not judged here."""
    if "material_for_mover" not in missed:
        return False
    punisher_mates = bool(missed.get("ends_in_mate")) and len(missed.get("line_san") or []) % 2 == 0
    return missed["material_for_mover"] > -1 and not punisher_mates


def chance_not_proved(missed: Dict[str, Any]) -> Optional[Tuple[str, str]]:
    """Why the line that was missed may not be called a chance: (check, reason), or None when it may.
    writer.packet asks the same question, so the facts never invite a sentence this file holds
    (held-out 20 Dec: k43 and k54 were told "which missed this" and then held for saying so)."""
    cp = missed.get("cp_at_end_for_mover")
    # Winning a piece is a chance even when the line ends level: g3 traps a bishop and takes it
    # (held-out 20 Dec, k45, a good lesson held).
    wins_a_piece = (missed.get("material_for_mover") or 0) <= -3 and missed.get("game_reply_missed", True)
    if isinstance(cp, (int, float)) and cp > -LEVEL and not wins_a_piece:
        return "punish_not_proved", "the punishing line does not end better for the side said to punish"
    if _wins_nothing(missed):
        return "chance_wins_nothing", ("the punishing line wins no material and gives no mate: say only that "
                                       "another move was stronger")
    return None


def _missed_line(stop: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    return next((b for b in stop.get("branches") or [] if b.get("missed")), None)


def false_claims(ans: Dict[str, Any], stop: Dict[str, Any]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    missed = _missed_line(stop)
    viewer = None
    try:
        side = chess.Board(stop["fen"]).turn
        viewer = side if stop.get("is_user") else (not side)
    except Exception:  # noqa: BLE001
        pass
    for where, text in _texts(ans):
        for sent in _SENT.findall(text or ""):
            # 1. a trade told as a piece lost
            for m in _TAKES_YOUR.finditer(sent):
                movs = [x for x in SAN_RE.finditer(sent[:m.start()]) if m.start() - x.end() <= 40]
                if not movs or _TRADE_WORDS.search(sent):
                    continue
                if where != "remember" and not _LOSS_FRAME.search(sent):
                    continue          # narrating both halves of an exchange is true
                if re.search(r"\btheir\b", m.group(0), re.I) and not _LOSS_FRAME.search(sent):
                    continue          # "Nxe5 took their bishop": a piece the viewer wins, never one he
                                      # loses. Held-out 18 Dec: 5 of 9 good stops held were this.
                if re.search(r"\b(?:your|their)\s+(?:pawn|knight|bishop|rook|queen|king)\b",
                             sent[movs[-1].end():m.start()], re.I):
                    continue          # "exd5 would lead to your rook taking ...": the taker is another piece
                pair = _other_half(stop, movs[-1].group(0))
                if pair and re.search(r"\b" + re.escape(_bare(pair)) + r"[+#]?,?\s+(?:would |could |then )?"
                                      r"(?:have )?(?:take|takes|taken|took|taking|captur\w*)\b", sent):   # case matters: bxc6 is not Bxc6
                    continue          # "Nxc2 took your bishop, and Qxc2 took their knight": told as a trade
                                      # ("... after Rxb2" is not: #61 still says a rook is lost)
                if _capture_is_a_trade(stop, movs[-1].group(0)) is True:
                    out.append({"beat": where, "check": "trade_told_as_lost",
                                "detail": f"{movs[-1].group(0)} is a take-back or is taken back: a trade, not a piece lost"})
            # 1b. "Your bishop was left where it could be taken" with no move named, about a piece
            # whose every capture in the line is taken back (re-rate 18 Dec, S04 move 15: Bc5+ Nxc5
            # bxc5 told as a piece left, and shown).
            frame = _LOSS_FRAME.search(sent) or re.search(r"\bcould be taken\b", sent, re.I)
            if viewer is not None and frame and not SAN_RE.search(sent) and not _TRADE_WORDS.search(sent):
                own = [m for m in _LEFT_PIECE.finditer(sent) if m.start() < frame.start()]
                if own:
                    m = own[-1]
                    color = viewer if m.group(1).lower() == "your" else (not viewer)
                    if _piece_captures_are_trades(stop, _beat_lines(stop, ans, where), color,
                                                  _PTYPE[m.group(2).lower()]) is True:
                        out.append({"beat": where, "check": "trade_told_as_lost",
                                    "detail": f"'{m.group(0)}' is said to be left to be taken, but every capture "
                                              f"of it in the line is taken back: a trade, not a piece lost"})
            # 2. a missed chance the line does not prove
            if _CHANCE.search(sent) and missed is not None:
                unproved = chance_not_proved(missed)
                game = list(missed.get("game_line_san") or
                            ([missed["san"], missed["game_reply_san"]] if missed.get("game_reply_san") else []))
                n = _shared(game, list(missed["line_san"]))
                if unproved and unproved[0] == "punish_not_proved":
                    out.append({"beat": where, "check": unproved[0], "detail": unproved[1]})
                elif n >= 2 and n % 2 == 0 and not _STARTED.search(sent):
                    out.append({"beat": where, "check": "punish_not_proved",
                                "detail": "the game followed the punishing line past its first reply: nothing was missed there"})
                elif unproved and not _STARTED.search(sent):
                    out.append({"beat": where, "check": unproved[0], "detail": unproved[1]})
            # 3. a move that is not legal where the sentence puts it
            for m in _WITH_MOVE.finditer(sent):
                punish = True
                if punish and missed is None:
                    continue
                # "punished it with X": X is the punisher's reply, so only the position after the
                # punished move counts. "could have played X": the stop position, or after its move.
                boards = [] if punish else [chess.Board(stop["fen"])]
                if missed is not None:
                    steps = _replay(stop["fen"], [missed["san"]])
                    if steps:
                        b = steps[0][0].copy(stack=False)
                        b.push(steps[0][1])
                        boards.append(b)
                legal = any(_names_a_legal_move(b, m.group(1)) for b in boards)
                if not legal:
                    out.append({"beat": where, "check": "move_not_legal_there",
                                "detail": f"{m.group(1)} cannot be played in the position this sentence is about"})
        # 4. "when they leave a piece" about his own piece
        if where == "remember" and viewer is not None and _THEY_LEAVE.search(text or "") \
                and re.search(r"\btake\w*\s+your\b", text or "", re.I):
            out.append({"beat": "remember", "check": "wrong_side",
                        "detail": "the piece left to be taken is the viewer's own, not theirs"})
    # 5. the piece named is the piece on the board, and nobody "gets nothing back" for what he took
    from services.watch_session.same_piece import nothing_back_problems, piece_problems
    return out + piece_problems(ans, stop) + nothing_back_problems(ans, stop)
