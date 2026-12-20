"""A card's lead sentence and arrows, built from one proved tactic tag.

Scopes: docs/observation_detectors_scope.md and
docs/caption_from_board_meaning_scope.md (both signed). The tag comes from
services/tactic_tags.py, where a board prover with an independent verifier
confirmed it; this module only puts the tag's own pieces and squares into
words and arrows, so the sentence and the picture cannot disagree with the
proof or with each other.

Only tags whose tactic happens on the move itself (`at_ply == 0`) are used:
the 2026-11-13 hand check found half the forks and discovered attacks land
later in the line, and "b4 was a fork" for a fork five plies on is false.

Words follow the caption rules: very easy English, no numbers, and no move in
notation except the played move, the better move and the reader's own answer.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

import chess

from services.line_balance import LOST, NOT_LOST, lost_or_not

_NAME = {chess.PAWN: "pawn", chess.KNIGHT: "knight", chess.BISHOP: "bishop",
         chess.ROOK: "rook", chess.QUEEN: "queen", chess.KING: "king"}

# One plain lesson per tactic, used when the card has no lesson of its own.
LESSON = {
    "fork": "Before you move, look for a move that attacks two things at once.",
    "free_piece": "Before you move, check which pieces have nothing guarding them.",
    # A "free piece" the line wins back: what was really given for what.
    "uneven_trade": "Before you take or leave a piece, count what you give and what you get back.",
    # The piece had just taken something: taking it is taking back, not a gift.
    "take_back": "When they take something, look first at what can take back.",
    "forced_mate": "Look at every check first: one of them can end the game.",
    "back_rank_mate": "A king shut in behind its own pawns can be mated on the back rank.",
    "discovered_attack": "When a piece moves, check what the piece behind it now attacks.",
    "pin": "A piece in front of a bigger one cannot move away safely.",
    "skewer": "When a big piece is attacked, look at what stands behind it.",
}

# Which tag the card leads with, by the card's story (punishment = what the
# move allowed; opportunity = what it missed).
_KIND_ORDER = {
    "punishment": ("allowed", "missed"),
    "opportunity": ("missed", "allowed"),
}


def _piece_name(board: chess.Board, square: Optional[str]) -> Optional[str]:
    if not square:
        return None
    try:
        p = board.piece_at(chess.parse_square(square))
    except ValueError:
        return None
    return _NAME.get(p.piece_type) if p else None


def free_piece_holds(tag: Dict[str, Any], *, fen_before: str, played_san: str,
                     line: Sequence[str]) -> Tuple[str, Optional[str]]:
    """("lost", None) when the whole stored line leaves the free piece lost;
    ("uneven", what comes back) when the line wins something back but the
    side still gives clearly more ("a bishop" for a rook); ("no", None) when
    the line gives it back, trades, or cannot tell (services/piece_claims.py).

    a51c794e 16.Rxc5: "your rook on c5 has nothing guarding it, and their
    bishop takes it" was true of one move; four moves later the student had
    their rook back, so the card may not call the rook free."""
    from services.piece_claims import what_comes_back

    move = tag.get("move") or ""
    full = ([played_san, *line] if tag.get("kind") == "allowed" else list(line))
    at = 1 if tag.get("kind") == "allowed" else 0
    if len(full) <= at or str(full[at]) != move:
        return "no", None
    word = lost_or_not(fen_before, full, at)[0]
    if word == LOST:
        return "lost", None
    back = what_comes_back(fen_before, full, at) if word == NOT_LOST else None
    return ("uneven", back) if back else ("no", None)


def lesson_for(tag: Dict[str, Any], sentence: Optional[str]) -> str:
    """The tactic's own lesson, for the words the card ships with."""
    if tag.get("motif") == "free_piece" and sentence:
        if _WHICH_TAKES in sentence or " was better for them." in sentence:
            return ""                    # which piece takes is the whole point
        if " takes back on " in sentence:
            return LESSON["take_back"]
        if "free piece" not in sentence:
            return LESSON["uneven_trade"]
    return LESSON.get(tag.get("motif"), "")


def _arrow(a: str, b: str, colour: str) -> Dict[str, Any]:
    return {"from": a, "to": b, "color": colour, "teach": True}


def _slider_behind(board: chess.Board, side: chess.Color, front: str, rear: str) -> Optional[str]:
    """That side's bishop, rook or queen that looks at `rear` through `front`."""
    f, r = chess.parse_square(front), chess.parse_square(rear)
    for sq in board.attackers(side, f):
        piece = board.piece_at(sq)
        if (piece.piece_type in (chess.BISHOP, chess.ROOK, chess.QUEEN)
                and f in chess.SquareSet(chess.between(sq, r))
                and not (chess.SquareSet(chess.between(sq, r))
                         & board.occupied & ~chess.BB_SQUARES[f])):
            return chess.square_name(sq)
    return None


def pick_tag(tags: List[Dict[str, Any]], story: Optional[str]) -> Optional[Dict[str, Any]]:
    """The tag a fault card leads with: immediate tactics only, the story's kind
    first, and within a kind the order tactic_tags stores (mate first)."""
    usable = [t for t in tags or [] if t.get("at_ply") == 0
              and t.get("kind") in ("missed", "allowed") and t.get("motif") in LESSON]
    order = _KIND_ORDER.get(story or "", ("missed", "allowed"))
    # A mate outranks every other lesson on the card, missed or allowed:
    # 52...Qb1+ of 3c8d0751 missed a mate in one AND hung the queen; the card
    # must lead with the mate.
    mates = [t for t in usable if t["motif"] in ("forced_mate", "back_rank_mate")]
    for pool in (mates, usable):
        for kind in order:
            for t in pool:
                if t["kind"] == kind:
                    return t
    return None


_WORTH = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9}
_WHICH_TAKES = " was stronger \u2014 take with "
_KIND = {name: kind for kind, name in _NAME.items()}


def _taken_by(board: chess.Board, move: chess.Move) -> Optional[int]:
    """The piece type this move takes, or None."""
    if board.is_en_passant(move):
        return chess.PAWN
    return board.piece_type_at(move.to_square) if board.is_capture(move) else None


def just_taken_by(board: chess.Board, move: chess.Move) -> Optional[Tuple[str, str]]:
    """(square, piece name) this move captures there, or None."""
    took = _taken_by(board, move)
    return (chess.square_name(move.to_square), _NAME[took]) if took else None


_CALLED_FREE = re.compile(r"\b(takes?) the \w+ \u2014 a free \w+\.")


def say_took_back(caption: Optional[str], played_san: str,
                  just_taken: Optional[Tuple[str, str]]) -> Optional[str]:
    """"Your opponent takes the bishop -- a free piece" about a bishop that had
    just taken something says "takes back on d2" instead. None when nothing changes."""
    if not just_taken or played_san.rstrip("+#").split("=")[0][-2:] != just_taken[0]:
        return None
    said = _CALLED_FREE.sub(lambda m: f"{m[1]} back on {just_taken[0]}.", caption or "", count=1)
    return said if said != caption else None


def what_the_capture_costs(fen_before: str, played_san: str,
                           line: Sequence[str]) -> Optional[str]:
    """"Bb7 lets Nxc7 take your queen. You take their queen back, but it costs
    you a rook for a knight." -- for a reply that takes a piece the stored line
    does not leave lost. None when the line says nothing of the kind."""
    from services.line_balance import NOT_LOST, lost_or_not
    if not line or lost_or_not(fen_before, [played_san, *line], 1)[0] != NOT_LOST:
        return None
    board = chess.Board(fen_before)
    takes = []                              # (san, square, the piece type taken)
    for san in [played_san, *line]:
        move = board.parse_san(san)
        takes.append((board.san(move), move.to_square, board.piece_type_at(move.to_square)
                      if not board.is_en_passant(move) else chess.PAWN))
        board.push(move)
    played, reply = takes[0], takes[1]
    mine = _NAME[reply[2]]
    start = f"After {played[0]}, {reply[0]} takes your {mine} on {chess.square_name(reply[1])}."
    later = any(i % 2 == 0 and t[2] and t[2] != chess.PAWN
                for i, t in enumerate(takes) if i)
    if played[2] and played[1] == reply[1]:              # "Nxe5 lets Nxe5 take" says nothing
        start = f"After {played[0]}, they take your {mine} on {chess.square_name(reply[1])}."
    if played[2] and played[1] == reply[1] and (
            _WORTH[played[2]] >= _WORTH[reply[2]] or not later):
        theirs = _NAME[played[2]]
        if theirs == mine:
            return f"{played[0]} trades {mine}s."
        if abs(_WORTH[played[2]] - _WORTH[reply[2]]) == 0:
            return f"{played[0]} trades your {mine} for their {theirs}."
        return (f"{played[0]} gives up your {mine} for their {theirs}."
                if _WORTH[played[2]] < _WORTH[reply[2]] else
                f"{played[0]} wins a {theirs} for your {mine}.")
    # Up to our first capture of a piece that they do not answer by taking.
    lost, won, upto = [reply[2]], [], None
    if played[2] and played[2] != chess.PAWN:
        won.append(played[2])
    for i in range(2, len(takes)):
        got = takes[i][2]
        if got and got != chess.PAWN:
            (won if i % 2 == 0 else lost).append(got)
            if i % 2 == 0 and upto is None:
                upto = got
        if i % 2 == 0 and got and not (i + 1 < len(takes) and takes[i + 1][2]):
            break
    # Like for like goes out, the piece that took ours last of all.
    taker = next((t[2] for t in takes[2:] if t[2] and t[1] == reply[1]), None)
    for piece in sorted(won, key=lambda p: p == taker):
        same = next((p for p in lost if _WORTH[p] == _WORTH[piece]), None)
        if same:
            lost.remove(same)
            won.remove(piece)
    if len(lost) == len(won) == 1 and _WORTH[lost[0]] > _WORTH[won[0]]:
        cost = f"that is your {_NAME[lost[0]]} for their {_NAME[won[0]]}."
        return start + (f" You take their {mine} back, but in the end {cost}"
                        if upto == reply[2] else f" In the end, {cost}")
    if sum(_WORTH[p] for p in lost) > sum(_WORTH[p] for p in won) + 1:
        return None
    if upto:
        return start + f" You take their {_NAME[upto]} in return."
    if played[2] and played[2] != chess.PAWN:
        return start + f" You took their {_NAME[played[2]]} first."
    return None


def _how_it_ends(board: chess.Board, line: Sequence[str]) -> str:
    """": the line ends with Qg7, checkmate" when the saved line gets there."""
    probe = board.copy(stack=False)
    for san in line:
        try:
            probe.push_san(san)
        except ValueError:
            return ""
        if probe.is_checkmate():
            ours = probe.turn != board.turn
            return f": the line ends with {san.rstrip('#')}, checkmate" if ours else ""
    return ""


def describe(tag: Dict[str, Any], *, fen_before: str, played_san: str,
             mover_is_user: bool, better_san: Optional[str] = None,
             line: Sequence[str] = (),
             just_taken: Optional[Tuple[str, str]] = None,
             ) -> Tuple[Optional[str], List[Dict[str, Any]]]:
    """(sentence, arrows) for one tag, or (None, []) when the facts do not
    carry what the sentence needs. Arrows are drawn on the board the card
    shows (after the played move) and only for ALLOWED tags, whose tactic is
    on that board; a MISSED tactic belongs to the board before the move.

    `just_taken` is (square, piece name) of what the move before this one
    captured, so a recapture is never called a free piece."""
    motif, kind = tag.get("motif"), tag.get("kind")
    facts = tag.get("facts") or {}
    move = tag.get("move") or ""
    try:
        before = chess.Board(fen_before)
        played = before.parse_san(played_san)
    except (ValueError, AssertionError):
        return None, []
    after = before.copy(stack=False)
    after.push(played)
    # The board the tactic is played on, and the board after it.
    tboard = before if kind == "missed" else after
    try:
        tmove = tboard.parse_san(move)
    except (ValueError, AssertionError):
        return None, []
    tafter = tboard.copy(stack=False)
    tafter.push(tmove)

    # Whose tactic, in the reader's words.
    reader_plays_it = (mover_is_user and kind == "missed") or (
        not mover_is_user and kind == "allowed")
    own, other = ("your", "their") if reader_plays_it else ("their", "your")
    mover_piece = _NAME.get(tafter.piece_at(tmove.to_square).piece_type) if tafter.piece_at(tmove.to_square) else "piece"
    arrows: List[Dict[str, Any]] = []
    taking_back = None
    frm, to = chess.square_name(tmove.from_square), chess.square_name(tmove.to_square)

    if motif == "fork":
        targets = [s for s in (facts.get("targets") or []) if isinstance(s, str)][:2]
        names = [(_piece_name(tafter, s), s) for s in targets]
        if len(names) < 2 or not all(n for n, _ in names):
            return None, []
        # Every piece it hits, once: the step under the card names the same
        # list (caption_facts.everything_it_hits), so the card cannot say
        # "your king and your rook" above "the queen and the rook".
        from services.caption_facts import everything_it_hits
        for n, sq in everything_it_hits(tafter, tmove.to_square) or []:
            if sq not in {s for _, s in names}:
                names.append((n, sq))
        _rank = {"king": 0, "queen": 1, "rook": 2, "bishop": 3, "knight": 3}
        names.sort(key=lambda n: _rank.get(n[0], 4))
        captured = tboard.piece_at(tmove.to_square) if tboard.is_capture(tmove) else None
        lead = (f"{own} {mover_piece} takes {other} {_NAME[captured.piece_type]} on {to}, then "
                if captured else f"{own} {mover_piece} on {to} ")
        hit = [f"{other} {n} on {sq}" for n, sq in names if n != "king"]
        hit_said = hit[0] if len(hit) == 1 else ", ".join(hit[:-1]) + f" and {hit[-1]}"
        king = next((sq for n, sq in names if n == "king"), None)
        body = (f"{lead}checks {other} king on {king} and attacks {hit_said}" if king
                else f"{lead}attacks {hit_said}") + " at once"
        arrows = [_arrow(frm, to, "blue")] + [_arrow(to, s, "green" if reader_plays_it else "red") for _, s in names]
    elif motif == "free_piece":
        sq = facts.get("captured_square")
        name = facts.get("captured_piece") or _piece_name(tboard, sq)
        if not sq or not name:
            return None, []
        held, back = free_piece_holds(tag, fen_before=fen_before, played_san=played_san,
                                      line=line)
        if held == "no":
            return None, []
        took = _taken_by(before, played)
        if kind == "missed" and took and played.to_square == tmove.to_square:
            # They did take it, with another piece: never "missed".
            from services.card_reason import which_piece_takes
            words = which_piece_takes(before, played, tmove) if better_san == move else None
            if words and mover_is_user:
                return f"You played {played_san}; {move} was stronger \u2014 {words}.", []
            if words:
                return (f"Your opponent took your {name} with their {_NAME[before.piece_type_at(played.from_square)]}. "
                        f"{move} was better for them."), []
            return None, []
        arrows = [_arrow(frm, sq, "blue" if reader_plays_it else "red")]
        if held == "uneven":
            # Taken, and something comes back, but less than it was worth.
            loser = "you" if other == "your" else "they"
            body = (f"{own} {mover_piece} takes {other} {name} on {sq}, and {loser} get only {back}"
                    + ("" if " for " in back else " back"))
            if mover_is_user and kind == "allowed":
                sentence = f"After {played_san}, {body}."
                if better_san and better_san != played_san:
                    sentence += f" {better_san} was better."
            elif mover_is_user:
                sentence = f"You missed {move}: {body}."
            elif kind == "missed":
                sentence = f"Your opponent missed {move}: {body}."
            else:
                sentence = f"Their {played_san} lets you play {move}: {body}."
            return sentence, (arrows if kind == "allowed" else [])
        # Free means nothing was paid for it (R152). Both sides count alike.
        if kind == "missed" and just_taken and just_taken[0] == sq:
            who = "You" if mover_is_user else "Your opponent"
            taking_back = (f"{who} missed {move}: {own} {mover_piece} takes back on {sq}, where "
                           f"{other} {name} had just taken {own} {just_taken[1]}.")
        if kind == "allowed" and took:
            if _WORTH[took] >= _WORTH.get(_KIND.get(name), 0):
                return None, []
            if not mover_is_user:
                return (f"Their {played_san} takes a {_NAME[took]}, but you can play {move}: "
                        f"you win a {name} for a {_NAME[took]}."), arrows
            sentence = (f"{played_san} takes a {_NAME[took]}, but {own} {mover_piece} takes "
                        f"{other} {name} on {sq}.")
            if better_san and better_san != played_san:
                sentence += f" {better_san} was better."
            return sentence, arrows
        body = f"{other} {name} on {sq} has nothing guarding it, and {own} {mover_piece} takes it"
    elif motif in ("forced_mate", "back_rank_mate"):
        how = " on the back rank" if motif == "back_rank_mate" else ""
        check = " with check" if tafter.is_check() else ""
        body = (f"{own} {mover_piece} comes to {to}, and it is checkmate{how}"
                if tafter.is_checkmate() else
                f"{own} {mover_piece} comes to {to}{check}, and mate{how} cannot be stopped"
                + _how_it_ends(tboard, line))
        arrows = [_arrow(frm, to, "blue" if reader_plays_it else "red")]
    elif motif == "discovered_attack":
        slider_sq = facts.get("slider_square")
        target_sq = facts.get("target_square") or facts.get("checked_square")
        slider = _piece_name(tafter, slider_sq)
        target = _piece_name(tafter, target_sq)
        if not (slider and target):
            return None, []
        body = (f"moving {own} {mover_piece} from {frm} opens {own} {slider} on {slider_sq} "
                f"onto {other} {target} on {target_sq}")
        arrows = [_arrow(frm, to, "blue"), _arrow(slider_sq, target_sq, "green" if reader_plays_it else "red")]
    elif motif in ("pin", "skewer"):
        fs, rs = facts.get("front_square"), facts.get("rear_square")
        front, rear = _piece_name(tafter, fs), _piece_name(tafter, rs)
        if not (front and rear):
            return None, []
        # The piece on the line is the one that pins, and it is not always the
        # one that moved: a knight on f5 cannot pin a pawn on g6, and a pawn
        # stepping off a bishop's diagonal only opens it.
        line_sq = _slider_behind(tafter, tboard.turn, fs, rs)
        if line_sq is None or line_sq == _slider_behind(tboard, tboard.turn, fs, rs):
            return None, []                  # no such line, or it was there already
        if line_sq == to:
            lead = f"{own} {mover_piece}"
        else:
            lead = (f"your {mover_piece} opens the line, and your " if reader_plays_it else
                    f"their {mover_piece} opens the line, and their "
                    ) + f"{_piece_name(tafter, line_sq)} on {line_sq}"
        if motif == "pin":
            body = f"{lead} pins {other} {front} on {fs} to {other} {rear} on {rs}"
        else:
            body = (f"{lead} attacks {other} {front} on {fs}, and when it moves, "
                    f"{other} {rear} on {rs} falls")
        arrows = [_arrow(frm, to, "blue"), _arrow(line_sq, fs, "red"), _arrow(fs, rs, "red")]
    else:
        return None, []

    label = {"fork": "a fork", "free_piece": "a free piece", "forced_mate": "a forced mate",
             "back_rank_mate": "a back-rank mate", "discovered_attack": "a discovered attack",
             "pin": "a pin", "skewer": "a skewer"}[motif]
    if taking_back:
        sentence = taking_back
    elif mover_is_user and kind == "missed":
        sentence = f"You missed {label}: with {move}, {body}."
    elif mover_is_user and kind == "allowed":
        sentence = f"{played_san} allows {label}: {body}."
        if better_san and better_san != played_san:
            sentence += f" {better_san} was better."
    elif kind == "missed":
        sentence = f"Your opponent missed {label}: with {move}, {body}."
    else:
        sentence = f"Their {played_san} allows {label}: play {move}. {body[0].upper() + body[1:]}."
    # A sentence that starts with a move keeps the move's own case ("c4 ...").
    if kind == "allowed":
        return sentence, arrows
    # A MISSED tactic lives on the board before the move. Draw it on the board
    # the card shows only when it is still exactly there: the same move is
    # legal with the turn handed back, and the played move touched none of
    # the squares in the picture (the same test _missed_move_arrow uses).
    touched = {chess.square_name(played.from_square), chess.square_name(played.to_square)}
    squares = {a["from"] for a in arrows} | {a["to"] for a in arrows}
    probe = after.copy(stack=False)
    still_there = False
    if not probe.is_check():
        probe.push(chess.Move.null())
        still_there = tmove in probe.legal_moves and not (squares & touched)
    return sentence, (arrows if still_there else [])
