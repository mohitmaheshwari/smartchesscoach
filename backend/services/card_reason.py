"""One reason per review card; every part of the card follows it.

A game-review card has five parts that each used to pick their own reason: the
tag, the caption, the coach's question, the Why answer and the arrows. Found on
23.Qc3 of a Pirc: the tag said the king was attacked, the caption said a5 kicked
a bishop, the question asked about the king, the Why said the queen left a rook.

Two jobs, both plain board code (no engine, no model, no database):

  * ``free_move`` proves one reason end to end and returns the words and arrows
    for all five parts. It is the same on the card and behind the Why button.
  * ``align`` drops any part that talks about something the caption does not.

Nothing is invented: a part that cannot be matched to the caption is left out.
"""
from __future__ import annotations

import contextvars
import re
from typing import Any, Dict, List, Optional, Sequence, Set

import chess

from services.caption_facts import PIECE_VALUE_CP, legal_exchange_gain

# A threat worth less than this is not a threat a student would feel.
MIN_THREAT_CP = 200

# A game's saved lines run to a dozen moves; these proofs were written and
# checked on the first four, and the moves after that decide nothing here.
LINE_MOVES = 4


# ── what a sentence is about ────────────────────────────────────────────

_SUBJECTS = {
    "king": re.compile(r"\b(?:king|king's|castl\w+|checkmate|mates?|mating|in check)\b", re.I),
    "material": re.compile(
        r"\b(?:hang(?:s|ing)?|undefended|unguarded|guard(?:s|ed|ing)?|defend(?:s|ed|ing)?"
        r"|free|takes?|taking|captures?|win(?:s|ning)? (?:a|the|your|their|back|material)"
        r"|los(?:e|es|ing) (?:a|the|your|their)|fork\w*|pin(?:s|ned|ning)?|skewer\w*"
        r"|discovered|double attack|attacks?|attacking|threat\w*|falls|trapped|safe)\b", re.I),
    "opening": re.compile(r"\b(?:opening|develop\w*|bring\w* (?:a|your) .*? out|cent(?:er|re))\b", re.I),
    "structure": re.compile(r"\b(?:pawns?|isolated|doubled|backward|structure)\b", re.I),
    "endgame": re.compile(r"\b(?:endgame|passed pawn|promot\w+|queening|active king)\b", re.I),
    "activity": re.compile(
        r"\b(?:passive|active|retreat\w*|room|outpost|open file|better square|rim|develop\w*)\b", re.I),
}

# The tag's topic -> what the caption must be about for the tag to be true of it.
# A topic that is missing here names no single reason, so it never shows.
_TOPIC_SUBJECT = {
    "king_safety": {"king"},
    "piece_safety": {"material"},
    "missed_tactic": {"material"},
    "tactical_oversight": {"material"},
    "calculation_depth": {"material"},
    "piece_activity": {"activity"},
    "opening_knowledge": {"opening"},
    "endgame_technique": {"endgame"},
    "pawn_structure": {"structure"},
}


# "Bh6 offers a bishop trade: if Bxh6, Qxh6 takes back." (caption_rules.
# trade_offer) is an even swap: nothing is won or lost, so its "takes" does
# not make the card about material, and it unlocks no tactic tag.
_EVEN_TRADE_OFFER = re.compile(
    r"\S+ offers (?:a \w+ trade|to trade the \w+ for the \w+): if \S+, \S+ takes back\.")


def subjects(text: Optional[str]) -> Set[str]:
    text = _EVEN_TRADE_OFFER.sub(" ", text or "")
    return {name for name, rx in _SUBJECTS.items() if rx.search(text)}


def allowed_topics(caption: Optional[str]) -> List[str]:
    """Tag topics the caption really talks about."""
    said = subjects(caption)
    return sorted(t for t, need in _TOPIC_SUBJECT.items() if need & said)


# ── the one reason we can prove outright ────────────────────────────────

def _name(board: chess.Board, square: int) -> str:
    piece = board.piece_at(square)
    return chess.piece_name(piece.piece_type) if piece else ""


def _capture_threats(board: chess.Board, side: chess.Color) -> Dict[int, int]:
    """square -> what `side` would win by taking there if it were its move."""
    work = board.copy(stack=False)
    if work.turn != side:
        if work.is_check():
            return {}
        work.push(chess.Move.null())
    out: Dict[int, int] = {}
    for move in work.legal_moves:
        if not work.is_capture(move) or work.is_en_passant(move) or move.to_square in out:
            continue
        gain = legal_exchange_gain(work, move.to_square, side)
        if gain > 0:
            out[move.to_square] = gain
    return out


def _parse(board: chess.Board, san: Optional[str]) -> Optional[chess.Move]:
    try:
        return board.parse_san(str(san or "").strip())
    except ValueError:
        return None


def _arrow(move: chess.Move, color: str) -> Dict[str, Any]:
    return {"from": chess.square_name(move.from_square),
            "to": chess.square_name(move.to_square), "color": color, "teach": True}


def free_move(
    fen_before: str,
    played_san: str,
    best_san: Optional[str],
    pv_after_played: Sequence[str],
) -> Optional[Dict[str, Any]]:
    """The better move made a threat first; the move played gave them a free move.

    Every clause is checked on the board:

      * the better move is quiet and newly threatens to win one of their pieces;
      * their reply to the move played is quiet, and threatens a piece of ours
        that the move played stopped guarding;
      * after the better move that same reply threatens nothing, does not deal
        with our threat, and our threat still wins the piece.
    """
    try:
        before = chess.Board(fen_before)
    except ValueError:
        return None
    us, them = before.turn, not before.turn
    played, best = _parse(before, played_san), _parse(before, best_san)
    if played is None or best is None or played == best or before.is_check():
        return None
    if before.is_capture(played) or before.is_capture(best) or before.gives_check(best):
        return None

    after_played = before.copy(stack=False)
    after_played.push(played)
    reply = _parse(after_played, (list(pv_after_played or []) or [None])[0])
    if reply is None or after_played.is_capture(reply) or after_played.gives_check(reply):
        return None
    reply_san = after_played.san(reply)

    # Their reply hits something of ours that the moved piece used to guard.
    hit = after_played.copy(stack=False)
    hit.push(reply)
    threats = {
        sq: cp for sq, cp in _capture_threats(hit, them).items()
        if cp >= MIN_THREAT_CP and reply.to_square in hit.attackers(them, sq)
        and sq != played.to_square
    }
    if not threats:
        return None
    target = max(threats, key=threats.get)
    if not (played.from_square in before.attackers(us, target)
            and played.to_square not in hit.attackers(us, target)
            and not hit.attackers(us, target)):
        return None

    # The better move makes a threat that was not there before.
    after_best = before.copy(stack=False)
    after_best.push(best)
    old = _capture_threats(before, us)
    ours = {
        sq: cp for sq, cp in _capture_threats(after_best, us).items()
        if cp >= MIN_THREAT_CP and sq not in old
        and best.to_square in after_best.attackers(us, sq)
    }
    if not ours:
        return None
    prize = max(ours, key=ours.get)

    # The same reply no longer works after it.
    if reply not in after_best.legal_moves or after_best.san(reply) != reply_san:
        return None
    answered = after_best.copy(stack=False)
    answered.push(reply)
    if target in _capture_threats(answered, them):
        return None
    capture = next((m for m in answered.legal_moves
                    if m.from_square == best.to_square and m.to_square == prize), None)
    if capture is None or legal_exchange_gain(
            answered, prize, us, first_move=capture) < MIN_THREAT_CP:
        return None

    mover, mine = _name(before, played.from_square), _name(hit, target)
    hitter, theirs = _name(after_best, best.to_square), _name(after_best, prize)
    tsq, psq = chess.square_name(target), chess.square_name(prize)
    played_san, best_san = before.san(played), before.san(best)
    return {
        "kind": "free_move",
        "caption": (
            f"{best_san} was better. It attacks their {theirs} on {psq}, so they must react. "
            f"{played_san} gives them time for {reply_san}, which attacks your {mine} on {tsq}."),
        "why": (
            f"Your {mover} was guarding your {mine} on {tsq}. After {played_san} it isn't, so "
            f"{reply_san} attacks a {mine} with no guard. If you play {best_san} first, "
            f"{reply_san} doesn't work: your {hitter} takes their {theirs}."),
        "idea": "You could have made a threat of your own first.",
        "question": f"What could you attack first, so they have no time for {reply_san}?",
        "hint": f"Look at their {theirs} on {psq}. Which of your moves hits it?",
        "badge": {"emoji": "⚔", "label": "Missed chance", "subtype_short": "attack first"},
        "better_move": best_san,
        "arrows": [
            _arrow(best, "blue"),
            _arrow(capture, "green"),
            _arrow(reply, "red"),
            _arrow(chess.Move(reply.to_square, target), "red"),
        ],
    }


# ── the reason behind a caption that only described a pattern ───────────
#
# Some caption sentences are true of the board and still not why the move was
# wrong ("it also hits the pawn on c7" about a knight that was hitting the
# queen). Each family listed in _WEAK is checked against the stored engine
# lines, and the sentence is replaced by the reason that holds up. When none
# does, the sentence goes and the better move stays.

_WEAK = (
    # the same piece, on a square that attacks more
    re.compile(r" — it also hits the \w+ on [a-h][1-8]\."
               r" The same piece on a square that attacks more things is the better move\."
               r"(?: You attack [a-h][1-8] (?:as often as|more often than) they defend it\."
               r"(?: One more attacker wins it\.| That is how a weak pawn falls\.)?)?"),
    # a square described, and nothing said about what the move does from there
    re.compile(r" — it puts your knight on a square where (?:your \w+ on [a-h][1-8] defends it and"
               r" no enemy pawn attacks it|no pawn can chase it away)\."),
    re.compile(r" — it trades their \w+\."),
)

# Good habits, said about any move that fits: only when nothing more is proved.
_CENTER = re.compile(r" — it moves into the middle, where it takes squares away from their pieces\.")
_DEVELOP = re.compile(r" — it brings a new piece into the game\.")
_SLOW_PAWN = re.compile(r" — (?P<tip>In the opening, a slow pawn move wastes time — bring a piece out "
                        r"toward the middle instead\.)")


# "it attacks the X on Y": true, but Y has to be what is really under threat.
_ATTACKS = re.compile(
    r" — it attacks the \w+ on ([a-h][1-8])"
    r"(?: that nothing is guarding, and your \w+ can take it next move"
    r"|, which only their \w+ defends)?\."
    r"(?: When a pawn attacks a piece, they have to stop and answer it\.)?")

# "it takes the X": with a promise about what comes after, which has to hold.
_TAKES = re.compile(
    r"(?P<lead> — it takes the \w+(?: that was attacking your \w+ on [a-h][1-8]| on [a-h][1-8]))"
    r"(?:(?P<check> with check), so you come out ahead\."
    r"|\. (?P<free>Before every move, look for a free piece to take — being a piece up makes"
    r" everything easier\.)"
    r"|\. (?:Even after they take back, the trade leaves them worse off\."
    r"|After they take back, the attacker is gone AND their pawns are left in a mess\.))")

# Said about any loose pawn, so it turned up on move thirteen.
_LATE = re.compile(r" Late in the game, go looking for pawns nobody guards\.")


def _late_in_the_game(board: chess.Board) -> bool:
    return sum(len(board.pieces(kind, side)) for side in chess.COLORS
               for kind in (chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN)) <= 6


def _and(parts: Sequence[str]) -> str:
    return " and ".join(parts)


def _at(board: chess.Board, square: int) -> str:
    return f"{_name(board, square)} on {chess.square_name(square)}"


def _worth(board: chess.Board, square: int) -> int:
    piece = board.piece_at(square)
    return PIECE_VALUE_CP.get(piece.piece_type, 0) if piece else 0


def _reply_wins(before, played, best, pv_after_played, pv_after_best=()) -> Optional[Dict[str, Any]]:
    """Their stored reply takes something for nothing, and would not after the better move."""
    us = before.turn
    after = before.copy(stack=False)
    after.push(played)
    reply = _parse(after, (list(pv_after_played or []) or [None])[0])
    if reply is None:
        reply = _biggest_loss(after)             # no line was stored for the move played
    if reply is None or not after.is_capture(reply) or after.is_en_passant(reply):
        return None
    target = reply.to_square
    gain = legal_exchange_gain(after, target, not us, first_move=reply)
    if target == played.to_square:
        gain -= _worth(before, target)          # they are only taking back
    if gain < 100:
        return None
    instead = before.copy(stack=False)
    instead.push(best)
    if target != played.to_square and reply in instead.legal_moves and instead.is_capture(reply):
        if legal_exchange_gain(instead, target, not us, first_move=reply) >= gain:
            return None                          # the better move loses it too
    if target != played.to_square and after.san(reply) in _line(before, best, pv_after_best):
        return None                              # the engine's own line lets them take it too
    reply_san, lost = after.san(reply), _at(after, target)
    held = before.attackers(us, target)
    still = after.attackers(us, target)
    if target == played.to_square and 100 <= gain < 200 and _worth(after, target) >= 300:
        text = f"After the trades on {chess.square_name(target)} you are a pawn down."
        if before.is_capture(played):
            return None
    elif target == played.to_square:
        text = f"{reply_san} takes your {lost}."
    elif played.from_square in held and played.to_square not in still:
        text = (f"Your {_name(before, played.from_square)} was guarding the {lost}. "
                f"Now {reply_san} takes it.")
    elif any(sq not in still for sq in held if sq != played.from_square):
        cut = next(sq for sq in held if sq != played.from_square and sq not in still)
        text = (f"It blocks your {_name(before, cut)} from guarding the {lost}, "
                f"so {reply_san} takes it.")
    else:
        text = f"It lets {reply_san} take your {lost}."
    return {"kind": "reply_wins", "played": text,
            "arrows": [_arrow(reply, "darkred"), _arrow(best, "blue")]}


def _biggest_loss(after: chess.Board) -> Optional[chess.Move]:
    """Their capture that wins the most, when it wins at least a minor piece's worth."""
    best_gain, found = MIN_THREAT_CP - 1, None
    for move in after.legal_moves:
        if after.is_capture(move) and not after.is_en_passant(move):
            gain = legal_exchange_gain(after, move.to_square, after.turn, first_move=move)
            if gain > best_gain:
                best_gain, found = gain, move
    return found


def _better_takes(before, best, pv_after_best=(), last_capture=None) -> Optional[Dict[str, Any]]:
    """The better move simply wins what it takes, or takes back what they just took."""
    if not before.is_capture(best) or before.is_en_passant(best):
        return None
    gain = legal_exchange_gain(before, best.to_square, before.turn, first_move=best)
    if gain < 100:
        return None
    prize = _at(before, best.to_square)
    after = before.copy(stack=False)
    after.push(best)
    free = not any(m.to_square == best.to_square for m in after.legal_moves)
    if not free and gain < _worth(before, best.to_square):
        more = _better_trade(before, best, pv_after_best, last_capture)
        if more and more["kind"] == "trade_then_takes":
            return more
    return {"kind": "better_takes",
            "better": f"it takes the {_name(before, best.to_square)} back"
            if last_capture == chess.square_name(best.to_square)
            else f"it takes the {prize}, and they can't take back" if free
            else f"it wins the {prize}" if gain >= _worth(before, best.to_square)
            else f"it takes the {prize} and comes out ahead",
            "arrows": [_arrow(best, "green")]}


def _material(board: chess.Board, side: chess.Color) -> int:
    return sum(len(board.pieces(kind, side)) * PIECE_VALUE_CP.get(kind, 0)
               for kind in chess.PIECE_TYPES)


def _why_trade(before: chess.Board, sq: int) -> Optional[str]:
    """Why trading off their piece there helps; None when the board does not say."""
    us, prize = before.turn, _name(before, sq)
    if not before.is_check():
        passed = _passed(before)
        for move in passed.legal_moves:
            if move.from_square != sq:
                continue
            passed.push(move)
            mate = passed.is_checkmate()
            passed.pop()
            if mate:
                return f". Their {prize} was threatening checkmate"
    if prize in ("queen", "rook") and _material(before, us) - _material(before, not us) >= 100:
        return ". You are ahead, so trading helps you"
    return None


def _better_trade(before, best, pv_after_best, last_capture=None) -> Optional[Dict[str, Any]]:
    """The better move takes something they can take back: what is really gained by it."""
    if not before.is_capture(best) or before.is_en_passant(best):
        return None
    us, sq, show = before.turn, best.to_square, [_arrow(best, "blue")]
    prize, mine = _name(before, sq), _name(before, best.from_square)
    line = _line(before, best, pv_after_best)
    boards = _after(before, best, line)

    def said(kind: str, words: str, *more) -> Dict[str, Any]:
        return {"kind": kind, "better": words, "arrows": show + list(more)}

    # What they threatened to take with the piece that is now gone.
    if not before.is_check():
        passed = _passed(before)
        for target in before.attacks(sq):
            piece = before.piece_at(target)
            hit = next((m for m in passed.legal_moves
                        if m.from_square == sq and m.to_square == target), None)
            if (piece is not None and piece.color == us and hit is not None
                    and target != best.from_square
                    and legal_exchange_gain(passed, target, not us, first_move=hit)
                    >= MIN_THREAT_CP):
                return said("takes_attacker",
                            f"it takes the {prize} that was about to take your "
                            f"{_at(before, target)}")
        if (_worth(before, best.from_square) <= _worth(before, sq) + 50
                and mine not in ("pawn", "king")
                and before.attackers(not us, best.from_square) - chess.SquareSet([sq])
                and _capture_threats(before, not us).get(best.from_square, 0) >= MIN_THREAT_CP):
            return said("saves_by_trade", f"your {mine} was under attack, and this trades it "
                                          f"for their {prize}")
    back = " back" if last_capture == chess.square_name(sq) else ""
    retake = _parse(boards[0], line[0]) if line and len(boards) > 1 else None
    if retake is None or retake.to_square != sq:
        return said("takes_back", f"it takes the {prize} back") if back else None
    retake_san, after = boards[0].san(retake).rstrip("+#"), boards[1]
    if len(line) > 1:
        follow = _parse(after, line[1])
        if (follow is not None and after.is_capture(follow) and not after.is_en_passant(follow)
                and legal_exchange_gain(after, follow.to_square, us, first_move=follow) >= 100):
            take = after.san(follow).rstrip("+#")
            second = _name(after, follow.to_square)
            if follow.to_square != sq:
                words = (f"it takes the {prize}{back}. After {retake_san}, {take} takes the "
                         f"{_at(after, follow.to_square)} too")
            elif second == prize:
                words = f"you get two {prize}s for your {mine}"
            else:
                words = f"you get a {prize} and a {second} for your {mine}"
            return said("trade_then_takes", words, _arrow(follow, "blue"))
    if _worth(before, best.from_square) > _worth(before, sq) + 50:
        return None                              # gives more than it gets: needs its own reason
    if boards[0].piece_type_at(retake.from_square) == chess.PAWN:
        file = chess.square_file(sq)

        def stacked(board):
            return len(board.pieces(chess.PAWN, not us) & chess.SquareSet(chess.BB_FILES[file]))
        if stacked(after) >= 2 and stacked(after) > stacked(before):
            return said("doubles_pawns",
                        f"it takes the {prize}{back}. After {retake_san}, "
                        f"they have two pawns stuck on one file")
    if prize != "pawn" and mine != "pawn" and not back:
        words = f"it trades {prize}s" if prize == mine else f"it trades your {mine} for their {prize}"
        why = _why_trade(before, sq)
        return said("trade", words + why) if why else None
    return said("takes_back", f"it takes the {prize} back") if back else None


def _better_attacks(before, best, pv_after_best, played=None) -> Optional[Dict[str, Any]]:
    """The better move attacks something, and they have to do something about it.

    Either taking it next would win material, or the engine's own reply moves
    the piece that was hit or takes the piece that hit it.
    """
    us = before.turn
    after = before.copy(stack=False)
    after.push(best)
    if after.is_check() or before.is_capture(best):
        return None

    def same_offer(target: int) -> bool:
        """The move played offers the very same trade."""
        return (played is not None and played.from_square == best.from_square
                and target in _after(before, played)[0].attacks(played.to_square))
    reply = _parse(after, (_line(before, best, pv_after_best) or [None])[0])
    if (reply is not None and reply.to_square == best.to_square
            and legal_exchange_gain(after, reply.to_square, not us, first_move=reply) >= 100):
        return None                              # they simply win the piece that attacks
    threats = _capture_threats(after, us)
    hit = []
    for sq in after.attacks(best.to_square):
        piece = after.piece_at(sq)
        if piece is None or piece.color == us or piece.piece_type == chess.KING:
            continue
        if best.from_square in before.attackers(us, sq):
            continue                             # it was attacking that already
        more = _worth(after, sq) - _worth(after, best.to_square)
        moved = reply is not None and reply.from_square == sq
        taken = reply is not None and reply.to_square == best.to_square
        if threats.get(sq, 0) >= MIN_THREAT_CP or (taken and more > 0) or (
                moved and not taken and more >= 0):
            hit.append(sq)
    if not hit:
        return None
    hit = sorted(hit, key=lambda sq: -_worth(after, sq))[:2]
    if len(hit) == 2 and _worth(after, hit[0]) >= 500 and _worth(after, hit[1]) < 300:
        hit = hit[:1]                            # a queen and a pawn: the queen
    names = _and([f"the {_at(after, sq)}" for sq in hit])
    if len(hit) == 1 and after.is_pinned(not us, hit[0]) and best.to_square in chess.SquareSet(
            after.pin(not us, hit[0])):
        return {"kind": "better_attacks", "squares": [chess.square_name(hit[0])],
                "better": f"it pins {names} to their king",
                "arrows": [_arrow(best, "blue"),
                           _arrow(chess.Move(best.to_square, hit[0]), "blue")]}
    if (len(hit) == 1 and after.is_pinned(not us, hit[0]) and threats.get(hit[0], 0) >= 200
            and not any(m.from_square == hit[0] for m in after.legal_moves)):
        return {"kind": "better_attacks", "squares": [chess.square_name(hit[0])],
                "better": f"it attacks {names}, which can't move because it is pinned "
                          f"to their king",
                "arrows": [_arrow(best, "blue"),
                           _arrow(chess.Move(best.to_square, hit[0]), "blue")]}
    same = after.piece_type_at(best.to_square)
    if (same != chess.PAWN and len(hit) == 1 and after.piece_type_at(hit[0]) == same
            and after.attackers(us, best.to_square)
            and best.to_square in after.attacks(hit[0])):
        why = _why_trade(before, hit[0])
        if why is None or same_offer(hit[0]):
            return None
        return {"kind": "better_attacks", "squares": [chess.square_name(hit[0])],
                "better": f"it offers to trade {chess.piece_name(same)}s{why}",
                "arrows": [_arrow(best, "blue"),
                           _arrow(chess.Move(best.to_square, hit[0]), "blue")]}
    return {"kind": "better_attacks", "squares": [chess.square_name(sq) for sq in hit],
            "better": f"it attacks {names}" + (" at once" if len(hit) > 1 else ""),
            "arrows": [_arrow(best, "blue")] + [
                _arrow(chess.Move(best.to_square, sq), "blue") for sq in hit]}


def _better_hits_a_pawn(before, best) -> Optional[Dict[str, Any]]:
    """The better move newly attacks a pawn it could win."""
    us = before.turn
    after = _after(before, best)[0]
    if after.is_check() or before.is_capture(best):
        return None
    threats = _capture_threats(after, us)
    for sq in after.attacks(best.to_square):
        if (threats.get(sq, 0) >= 100 and after.piece_type_at(sq) == chess.PAWN
                and best.from_square not in before.attackers(us, sq)):
            return {"kind": "better_hits_a_pawn", "better": f"it attacks the {_at(after, sq)}",
                    "arrows": [_arrow(best, "blue"),
                               _arrow(chess.Move(best.to_square, sq), "blue")]}
    return None


def _after(before: chess.Board, move: chess.Move, line: Sequence[str] = ()) -> List[chess.Board]:
    """The board after the move, then after each legal move of the stored line."""
    board = before.copy(stack=False)
    board.push(move)
    boards = [board]
    for san in line or []:
        step = _parse(board, san)
        if step is None:
            break
        board = board.copy()
        board.push(step)
        boards.append(board)
    return boards


def _line(before, best, pv_after_best) -> List[str]:
    """What follows the better move: stored lines may or may not start with it.

    A trade is written the same for both sides (Rxd2, then their Rxd2), so when
    the first move could be either, the reading that plays further is the line.
    """
    rest = list(pv_after_best or [])
    if not rest or _parse(before, rest[0]) != best:
        return rest
    if len(_after(before, best, rest)) > len(_after(before, best, rest[1:])):
        return rest
    return rest[1:]


def _left_hanging(before, played, best, pv_after_played, pv_after_best=()) -> Optional[Dict[str, Any]]:
    """Something of ours could be taken, the move left it there, and they take it."""
    us = before.turn
    boards = _after(before, played, list(pv_after_played or [])[:3])
    if len(boards) < 4:
        return None
    late = _parse(boards[2], list(pv_after_played)[2])
    if late is None or not boards[2].is_capture(late):
        return None
    target = late.to_square
    if (late not in boards[0].legal_moves or not boards[0].is_capture(late)
            or _name(before, target) != _name(boards[0], target)):
        return None
    gain = legal_exchange_gain(boards[0], target, not us, first_move=late)
    instead = _after(before, best)[0]
    saved = late not in instead.legal_moves or not instead.is_capture(late) or legal_exchange_gain(
        instead, target, not us, first_move=late) < 100
    if (gain < 100 or target == played.to_square or not saved
            or boards[0].san(late) in _line(before, best, pv_after_best)):
        return None
    lost = _at(before, target)
    return {"kind": "left_hanging",
            "played": f"Your {lost} was attacked, and it still is: {boards[0].san(late)} takes it.",
            "arrows": [_arrow(late, "darkred"), _arrow(best, "blue")]}


def _gets_trapped(before, played, best, pv_after_played) -> Optional[Dict[str, Any]]:
    """In the stored line something cheaper attacks a piece of ours and it has no safe square."""
    us = before.turn
    line = list(pv_after_played or [])
    boards = _after(before, played, line)
    for ply in (0, 2):
        if len(boards) <= ply + 1:
            break
        hunt, board = _parse(boards[ply], line[ply]), boards[ply + 1]
        if hunt is None or board.is_check() or boards[ply].is_capture(hunt):
            continue
        for target in board.attacks(hunt.to_square):
            piece = board.piece_at(target)
            if (piece is None or piece.color != us
                    or piece.piece_type in (chess.PAWN, chess.KING)
                    or _worth(board, hunt.to_square) >= _worth(board, target)
                    or hunt.to_square in boards[ply].attackers(not us, target)
                    or not _no_way_out(board, target, hunt.to_square, us)):
                continue
            if ply == 0:
                # The better move has to leave it a way out.
                instead = _after(before, best)[0]
                if hunt in instead.legal_moves:
                    there = instead.copy(stack=False)
                    there.push(hunt)
                    where = best.to_square if target == played.to_square else target
                    if (there.piece_at(where) == piece
                            and hunt.to_square in there.attackers(not us, where)
                            and _no_way_out(there, where, hunt.to_square, us)):
                        continue
            elif target != played.to_square:
                continue
            return {"kind": "trapped",
                    "played": (f"Then {boards[ply].san(hunt)} attacks your {_at(board, target)}, "
                               "and it has nowhere safe to go."),
                    "arrows": [_arrow(hunt, "red"),
                               _arrow(chess.Move(hunt.to_square, target), "darkred")]}
    return None


def _no_way_out(board: chess.Board, target: int, hunter: int, us: chess.Color,
                deeper: bool = True) -> bool:
    """Every move of the attacked piece, and every way of taking the attacker, still loses a lot.

    A check or a counter-threat elsewhere is not looked at, so this is only
    asked about moves the stored engine line really plays.
    """
    piece = board.piece_at(target)
    if legal_exchange_gain(_passed(board), target, not us) < MIN_THREAT_CP:
        return False
    for move in board.legal_moves:
        if move.from_square != target and move.to_square != hunter:
            continue
        took = _worth(board, move.to_square)
        trial = board.copy(stack=False)
        trial.push(move)
        spot = move.to_square if move.from_square == target else target
        here = trial.piece_at(spot)
        lost = (legal_exchange_gain(trial, spot, not us)
                if here is not None and here.color == us else 0)
        if lost - took >= MIN_THREAT_CP:
            continue
        # Taking the attacker does not help if what takes back attacks it again.
        if not deeper or move.from_square == target or not any(
                _attacked_again(trial, back, target, us) for back in trial.legal_moves
                if back.to_square == hunter):
            return False
    return piece is not None


def _attacked_again(board: chess.Board, back: chess.Move, target: int, us: chess.Color) -> bool:
    again = board.copy(stack=False)
    again.push(back)
    return (back.to_square in again.attackers(not us, target)
            and _no_way_out(again, target, back.to_square, us, deeper=False))


def _passed(board: chess.Board) -> chess.Board:
    work = board.copy(stack=False)
    work.push(chess.Move.null())
    return work


def _reply_stopped(before, played, best, pv_after_played) -> Optional[Dict[str, Any]]:
    """Their stored reply is a quiet move the better move would simply have taken."""
    us = before.turn
    after, instead = _after(before, played)[0], _after(before, best)[0]
    reply = _parse(after, (list(pv_after_played or []) or [None])[0])
    if (reply is None or after.is_capture(reply) or reply not in instead.legal_moves
            or instead.is_capture(reply)):
        return None
    there, here = instead.copy(stack=False), after.copy(stack=False)
    there.push(reply)
    here.push(reply)
    to = reply.to_square
    takers = [m for m in there.legal_moves if m.to_square == to
              and legal_exchange_gain(there, to, us, first_move=m) >= MIN_THREAT_CP]
    if not takers or legal_exchange_gain(here, to, us) > 0:
        return None
    by_best = [m for m in takers if m.from_square == best.to_square]
    if not by_best:
        return None
    reply_san = after.san(reply).rstrip("+#")
    return {"kind": "reply_stopped",
            "played": f"It lets them play {reply_san}.",
            "better": f"it stops {reply_san}, because your "
                      f"{_name(instead, best.to_square)} would take it",
            "arrows": [_arrow(reply, "red"), _arrow(best, "blue"),
                       _arrow(by_best[0], "blue")]}


def _check_answered(before, played, best, pv_after_played, pv_after_best) -> Optional[Dict[str, Any]]:
    """The same check comes either way, and only the better move has an answer ready."""
    after, instead = _after(before, played)[0], _after(before, best)[0]
    line = _line(before, best, pv_after_best)
    reply = _parse(after, (list(pv_after_played or []) or [None])[0])
    if reply is None or len(line) < 2 or _parse(instead, line[0]) != reply:
        return None
    if not (after.gives_check(reply) and instead.gives_check(reply)):
        return None
    here, there = after.copy(stack=False), instead.copy(stack=False)
    here.push(reply)
    there.push(reply)
    answer = _parse(there, line[1])
    if (answer is None or answer.from_square != best.to_square
            or any(m.to_square == answer.to_square and m.from_square == played.to_square
                   for m in here.legal_moves)):
        return None
    verb = "take" if there.is_capture(answer) else "block"
    return {"kind": "check_answered",
            "better": f"then you can {verb} {after.san(reply).rstrip('#')} with {there.san(answer)}",
            "arrows": [_arrow(reply, "red"), _arrow(best, "blue"), _arrow(answer, "blue")]}


def _threatens_mate(before, best) -> Optional[Dict[str, Any]]:
    """After the better move, checkmate is next unless they stop it."""
    after = _after(before, best)[0]
    if after.is_check():
        return None
    ours = _passed(after)
    for move in ours.legal_moves:
        ours.push(move)
        mate = ours.is_checkmate()
        ours.pop()
        if mate:
            return {"kind": "threatens_mate",
                    "better": f"it threatens checkmate with {ours.san(move).rstrip('#')}",
                    "arrows": [_arrow(best, "blue"), _arrow(move, "blue")]}
    return None


def _keeps_pin(before, played, best) -> Optional[Dict[str, Any]]:
    """The moved piece was pinning something to their king or queen; only the better move keeps it."""
    if before.is_capture(played) or before.is_capture(best):
        return None

    def pins(board: chess.Board, square: int) -> Dict[int, int]:
        piece = board.piece_at(square)
        if piece is None or piece.piece_type not in (chess.BISHOP, chess.ROOK, chess.QUEEN):
            return {}
        out: Dict[int, int] = {}
        for sq in board.attacks(square):
            front = board.piece_at(sq)
            if front is None or front.color == piece.color or front.piece_type in (
                    chess.PAWN, chess.KING, chess.QUEEN):
                continue
            lifted = board.copy(stack=False)
            lifted.remove_piece_at(sq)
            for far in lifted.attacks(square) - board.attacks(square):
                back = lifted.piece_at(far)
                if (back and back.color != piece.color and _worth(board, square) <= _worth(board, sq)
                        and back.piece_type in (chess.KING, chess.QUEEN)):
                    out[sq] = far
        return out

    if played.from_square != best.from_square:
        return None
    was = pins(before, played.from_square)
    gone = pins(_after(before, played)[0], played.to_square)
    kept = pins(_after(before, best)[0], best.to_square)
    for sq, far in was.items():
        if sq not in gone and kept.get(sq) == far:
            return {"kind": "keeps_pin",
                    "better": (f"it keeps their {_at(before, sq)} pinned to the "
                               f"{_name(before, far)}"),
                    "arrows": [_arrow(best, "blue"),
                               _arrow(chess.Move(best.to_square, far), "blue")]}
    return None


def real_reason(fen_before: str, played_san: str, best_san: Optional[str],
                pv_after_played: Sequence[str], pv_after_best: Sequence[str],
                last_capture: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """The first reason that holds up: what they win, what we could have won,
    what we could have attacked."""
    pv_after_played = list(pv_after_played or [])[:LINE_MOVES]
    pv_after_best = list(pv_after_best or [])[:LINE_MOVES]
    try:
        before = chess.Board(fen_before)
    except ValueError:
        return None
    played, best = _parse(before, played_san), _parse(before, best_san)
    if played is None or best is None or played == best:
        return None
    return next(_reasons(before, played, best, pv_after_played, pv_after_best, last_capture), None)


# The whole stored lines of the card being worded: the provers read only the
# first LINE_MOVES of each, but whether a piece "taken" stays lost is a
# question about the whole line (services/piece_claims.py).
_WHOLE_LINES: contextvars.ContextVar = contextvars.ContextVar("card_reason_whole_lines",
                                                              default=None)


def proved_reason(fen_before: str, played_san: str, best_san: Optional[str],
                  pv_after_played: Sequence[str], pv_after_best: Sequence[str],
                  last_capture: Optional[str] = None,
                  only_better: bool = False) -> Optional[Dict[str, Any]]:
    """real_reason, held over the whole stored line: a reason that says a piece
    is taken is used only when the line leaves it lost. One the line gives back
    is passed over for the next reason; one the line cannot settle ends the
    search, and the card asks instead (a51c794e 16.Rxc5).

    `only_better`: the first reason that says what the BETTER move does,
    skipping the ones about his move. The talk names the better move only
    with its proved why (22 Dec: "h3 was better." after Be6+, no reason,
    because the move's reason was about the bishop he left)."""
    from services.piece_claims import OK, reason_holds
    from services.line_balance import CANNOT_TELL

    whole = _WHOLE_LINES.get()
    full_played, full_best = list(pv_after_played or []), list(pv_after_best or [])
    if whole and whole[0] == (fen_before, played_san):
        full_played = whole[1] if len(whole[1]) >= len(full_played) else full_played
        full_best = whole[2] if len(whole[2]) >= len(full_best) else full_best
    try:
        for reason in reasons(fen_before, played_san, best_san, pv_after_played,
                              pv_after_best, last_capture):
            if only_better and not reason.get("better"):
                continue
            word = reason_holds(fen_before=fen_before, played_san=played_san,
                                best_san=str(best_san), pv_after_played=full_played,
                                pv_after_best=full_best, reason=reason)
            if word == OK:
                return reason
            if word == CANNOT_TELL:
                return None
    except (ValueError, KeyError, AttributeError):
        return None
    return None


def reasons(fen_before: str, played_san: str, best_san: Optional[str],
            pv_after_played: Sequence[str], pv_after_best: Sequence[str],
            last_capture: Optional[str] = None):
    """Every reason that holds up, in the order real_reason tries them, so a
    caller that must reject one (game_opening_words: a piece "taken" that the
    line gives back) can go on to the next."""
    pv_after_played = list(pv_after_played or [])[:LINE_MOVES]
    pv_after_best = list(pv_after_best or [])[:LINE_MOVES]
    try:
        before = chess.Board(fen_before)
    except ValueError:
        return
    played, best = _parse(before, played_san), _parse(before, best_san)
    if played is None or best is None or played == best:
        return
    yield from _reasons(before, played, best, pv_after_played, pv_after_best, last_capture)


def _reasons(before, played, best, pv_after_played, pv_after_best, last_capture):
    for prove in (
            lambda: _reply_wins(before, played, best, pv_after_played, pv_after_best),
            lambda: _left_hanging(before, played, best, pv_after_played, pv_after_best),
            lambda: _gets_trapped(before, played, best, pv_after_played)):
        reason = prove()
        if reason:
            yield reason
    yield from _better_reasons(before, played, best, pv_after_played, pv_after_best, last_capture)
    for prove in (
            lambda: _a_move_late(before, played, best, pv_after_played),
            lambda: _taking_it_is_mate(before, played, best, pv_after_played),
            lambda: _loses_a_move(before, played, best, pv_after_played, pv_after_best)):
        reason = prove()
        if reason:
            yield reason


def _a_move_late(before, played, best, pv_after_played) -> Optional[Dict[str, Any]]:
    """In the stored line the same piece goes where the better move put it, one move later."""
    boards = _after(before, played, list(pv_after_played or [])[:2])
    if played.from_square != best.from_square or len(boards) < 3 or before.is_capture(played):
        return None
    reply, then = _parse(boards[0], pv_after_played[0]), _parse(boards[1], pv_after_played[1])
    if then.from_square != played.to_square or then.to_square != best.to_square or (
            boards[0].is_capture(reply) or boards[1].is_capture(then)):
        return None
    return {"kind": "a_move_late",
            "played": f"After {boards[0].san(reply)}, your {_name(before, best.from_square)} goes "
                      f"to {chess.square_name(best.to_square)} anyway, so you lost a move.",
            "arrows": [_arrow(reply, "red"), _arrow(best, "blue")]}


def _chases(before, move, line) -> Optional[int]:
    """Their quiet reply attacks a piece of ours, and the stored line then moves it: its square."""
    us, boards = before.turn, _after(before, move, list(line or [])[:2])
    if len(boards) < 3:
        return None
    reply, then = _parse(boards[0], line[0]), _parse(boards[1], line[1])
    target = then.from_square
    if (boards[0].is_capture(reply) or boards[1].is_capture(then) or boards[1].is_check()
            or boards[1].piece_type_at(target) in (chess.PAWN, chess.KING)
            or target not in boards[1].attacks(reply.to_square)
            or _capture_threats(boards[0], not us).get(target, 0) >= MIN_THREAT_CP
            or _capture_threats(boards[1], not us).get(target, 0) < MIN_THREAT_CP):
        return None
    return target


def _loses_a_move(before, played, best, pv_after_played, pv_after_best) -> Optional[Dict[str, Any]]:
    """Their reply hits a piece the move put there, or one the better move would have moved."""
    us, target = before.turn, _chases(before, played, pv_after_played)
    if target is None or target not in (played.to_square, best.from_square) or (
            _chases(before, best, _line(before, best, pv_after_best)) is not None):
        return None
    after, reply = _reply_to(before, played, pv_after_played)
    instead = _after(before, best)[0]
    home = played.from_square if target == played.to_square else target
    spot = best.to_square if best.from_square == home else home
    if reply in instead.legal_moves and _capture_threats(
            _after(instead, reply)[0], not us).get(spot, 0) >= MIN_THREAT_CP:
        return None                              # the better move loses the same time
    name = _name(after, target)
    out = {"kind": "loses_a_move",
           "arrows": [_arrow(reply, "red"),
                      _arrow(chess.Move(reply.to_square, target), "red"), _arrow(best, "blue")]}
    if target == played.to_square:
        return {**out, "played": f"{after.san(reply)} attacks your {name} there, so you lose "
                                 "a move saving it."}
    return {**out, "then": "it steps away first",
            "played": f"Now {after.san(reply)} attacks your {name}, so you lose a move saving it."}


def _mates_by_force(board: chess.Board) -> Optional[str]:
    """A check that mates at once, or after every answer: its name."""
    def mate(at):
        for move in at.legal_moves:
            if at.gives_check(move) and _after(at, move)[0].is_checkmate():
                return move
        return None
    for check in board.legal_moves:
        if not board.gives_check(check):
            continue
        there = _after(board, check)[0]
        if all(mate(_after(there, answer)[0]) for answer in there.legal_moves):
            return board.san(check)
    return None


def _taking_it_is_mate(before, played, best, pv_after_played) -> Optional[Dict[str, Any]]:
    """Their quiet reply lands where we could take it, but taking it gets us mated."""
    us, (after, reply) = before.turn, _reply_to(before, played, pv_after_played)
    if reply is None or after.is_capture(reply) or after.gives_check(reply):
        return None

    def traps(board):
        """The mating check after every way of taking it; "" when one is safe, or there is none."""
        there, found = _after(board, reply)[0], ""
        for take in there.legal_moves:
            if take.to_square == reply.to_square:
                found = _mates_by_force(_after(there, take)[0])
                if not found:
                    return ""
        return found
    mate, instead = traps(after), _after(before, best)[0]
    if not mate or instead.turn != after.turn or (
            reply in instead.legal_moves and traps(instead)):
        return None
    square, mover = reply.to_square, played.from_square
    lead = (f"Your {_name(before, mover)} was guarding {chess.square_name(square)}. "
            if mover in before.attackers(us, square)
            and played.to_square not in after.attackers(us, square) else "")
    return {"kind": "taking_is_mate",
            "played": f"{lead}Now {after.san(reply)} comes in, and if you take it, {mate} "
                      + ("is checkmate." if mate.endswith("#") else "leads to checkmate."),
            "arrows": [_arrow(reply, "darkred"), _arrow(best, "blue")]}


def _trades_then_checks(before, best, pv_after_best) -> Optional[Dict[str, Any]]:
    """The better move trades, and the next move of the stored line is a safe check."""
    us, line = before.turn, _line(before, best, pv_after_best)
    boards = _after(before, best, line[:2])
    if not before.is_capture(best) or len(boards) < 3 or (
            _name(before, best.from_square) != _name(before, best.to_square)):
        return None
    back, then = _parse(boards[0], line[0]), _parse(boards[1], line[1])
    if (back.to_square != best.to_square or not boards[1].gives_check(then)
            or any(m.to_square == then.to_square for m in boards[2].legal_moves)):
        return None
    return {"kind": "trades_then_checks",
            "better": f"it trades {_name(before, best.from_square)}s first, and after "
                      f"{boards[0].san(back).rstrip('+#')} your {_name(boards[1], then.from_square)} "
                      f"comes to {chess.square_name(then.to_square)} with check",
            "arrows": [_arrow(best, "blue"), _arrow(then, "blue")]}


def _king_comes_up(before, played, best, pv_after_best) -> Optional[Dict[str, Any]]:
    """Late in the game: the better move walks the king up to one of their pawns."""
    us = before.turn
    if (before.piece_type_at(best.from_square) != chess.KING or before.is_check()
            or before.piece_type_at(played.from_square) == chess.KING
            or before.is_capture(best) or not _late_in_the_game(before)):
        return None
    for board in _after(before, best, _line(before, best, pv_after_best)):
        king = board.king(us)
        gone = chess.square_rank(king) - chess.square_rank(best.from_square)
        if (gone if us == chess.WHITE else -gone) < 1:
            continue
        for sq in board.attacks(king):
            pawn = chess.Piece(chess.PAWN, not us)
            if (board.piece_at(sq) == pawn == before.piece_at(sq)
                    and best.from_square not in before.attackers(us, sq)):
                return {"kind": "king_comes_up",
                        "better": f"it brings your king up: from {chess.square_name(king)} it "
                                  f"attacks the pawn on {chess.square_name(sq)}",
                        "arrows": [_arrow(best, "blue"),
                                   _arrow(chess.Move(best.to_square, king), "blue")]
                        if king != best.to_square else [_arrow(best, "blue")]}
    return None


def _clears_for_pawn(before, played, best, pv_after_best) -> Optional[Dict[str, Any]]:
    """Our own piece stood in front of our passed pawn; the better move lets the pawn run."""
    us, line = before.turn, _line(before, best, pv_after_best)
    boards = _after(before, best, line[:2])
    if (len(boards) < 3 or before.piece_type_at(best.from_square) == chess.PAWN
            or played.from_square == best.from_square):
        return None
    push = _parse(boards[1], line[1])
    if (boards[1].piece_type_at(push.from_square) != chess.PAWN
            or not _passed_pawn(boards[1], push.from_square, us)
            or chess.square_file(push.from_square) != chess.square_file(push.to_square)):
        return None
    ahead = chess.square_rank(best.from_square) - chess.square_rank(push.from_square)
    if (chess.square_file(best.from_square) != chess.square_file(push.from_square)
            or chess.square_file(best.to_square) == chess.square_file(push.from_square)
            or (ahead <= 0 if us == chess.WHITE else ahead >= 0)):
        return None
    return {"kind": "clears_for_pawn",
            "better": f"it gets your {_name(before, best.from_square)} out of the way, so your "
                      f"pawn on {chess.square_name(push.from_square)} can run",
            "arrows": [_arrow(best, "blue"), _arrow(push, "blue")]}


def _better_reason(before, played, best, pv_after_played, pv_after_best,
                   last_capture=None) -> Optional[Dict[str, Any]]:
    """What the better move does."""
    return next(_better_reasons(before, played, best, pv_after_played, pv_after_best,
                                last_capture), None)


def _better_reasons(before, played, best, pv_after_played, pv_after_best, last_capture=None):
    """Each thing the better move does, in the order _better_reason tries them."""
    for prove in (
            lambda: _threatens_mate(before, best),
            lambda: _better_takes(before, best, pv_after_best, last_capture),
            lambda: _trades_first(before, played, best, pv_after_best),
            lambda: _not_the_same_trade(
                _better_trade(before, best, pv_after_best, last_capture),
                before, played, best, pv_after_played),
            lambda: _gets_away_with_check(before, played, best, pv_after_best),
            lambda: _loses_castling(before, played, best, pv_after_played),
            lambda: _takes_it_first(before, played, best, pv_after_played),
            lambda: _centre_pawn(before, played, best),
            lambda: _reply_stopped(before, played, best, pv_after_played),
            lambda: _check_answered(before, played, best, pv_after_played, pv_after_best),
            lambda: _better_attacks(before, best, pv_after_best, played),
            lambda: _keeps_pin(before, played, best),
            lambda: _better_guards(before, played, best, pv_after_played),
            lambda: _moves_to_safety(before, played, best),
            lambda: _better_hits_a_pawn(before, best),
            lambda: _clears_for_pawn(before, played, best, pv_after_best),
            lambda: _trades_then_checks(before, best, pv_after_best),
            lambda: _king_comes_up(before, played, best, pv_after_best),
            lambda: _brings_out(before, played, best, pv_after_played, pv_after_best)):
        reason = prove()
        if reason:
            yield reason


def _reply_to(before, played, pv_after_played):
    """(board after the move played, their stored reply)."""
    after = _after(before, played)[0]
    return after, _parse(after, (list(pv_after_played or []) or [None])[0])


def _trades_first(before, played, best, pv_after_best) -> Optional[Dict[str, Any]]:
    """Trade first, and the very move that was played then comes with check."""
    line = _line(before, best, pv_after_best)
    boards = _after(before, best, line[:2])
    if not before.is_capture(best) or len(boards) < 3 or before.gives_check(played):
        return None
    back, then = _parse(boards[0], line[0]), _parse(boards[1], line[1])
    if back.to_square != best.to_square or then != played or not boards[1].gives_check(then):
        return None
    prize, mine = _name(before, best.to_square), _name(before, best.from_square)
    words = f"trades {prize}s" if prize == mine else f"takes the {prize}"
    return {"kind": "trades_first",
            "better": f"it {words} first, and then {boards[1].san(then)} comes with check",
            "arrows": [_arrow(best, "blue"), _arrow(then, "blue")]}


def _not_the_same_trade(reason, before, played, best, pv_after_played):
    """"It trades queens" is no reason when the move played lets them trade queens too."""
    if reason and reason["kind"] == "trade" and _they_trade_too(before, played, best,
                                                               pv_after_played):
        return None
    return reason


def _they_trade_too(before, played, best, pv_after_played) -> bool:
    """After the move played, their reply makes the trade the better move makes."""
    after, reply = _reply_to(before, played, pv_after_played)
    return reply is not None and after.is_capture(reply) and (
        _name(after, reply.to_square) == _name(before, best.from_square)
        and _name(after, reply.from_square) == _name(before, best.to_square))


def _takes_it_first(before, played, best, pv_after_played) -> Optional[Dict[str, Any]]:
    """The better move takes the piece that their stored reply takes or checks with."""
    after, reply = _reply_to(before, played, pv_after_played)
    if (reply is None or reply.from_square != best.to_square or not before.is_capture(best)
            or before.is_en_passant(best)
            or _they_trade_too(before, played, best, pv_after_played)
            or not (after.is_capture(reply) or after.gives_check(reply))
            or legal_exchange_gain(before, best.to_square, before.turn, first_move=best) < 0):
        return None
    return {"kind": "takes_it_first",
            "better": f"it takes the {_at(before, best.to_square)} before it can play "
                      f"{after.san(reply)}",
            "arrows": [_arrow(best, "blue")]}


def _gets_away_with_check(before, played, best, pv_after_best) -> Optional[Dict[str, Any]]:
    """Two of ours are attacked: one leaves with check, and then there is time for the other."""
    us, line = before.turn, _line(before, best, pv_after_best)
    if not before.gives_check(best) or before.is_check() or len(line) < 2:
        return None
    hit = _capture_threats(before, not us)
    boards = _after(before, best, line[:2])
    if hit.get(best.from_square, 0) < MIN_THREAT_CP or len(boards) < 3:
        return None
    then = _parse(boards[1], line[1])
    other = then.from_square
    if (hit.get(other, 0) < MIN_THREAT_CP - 100 or before.piece_at(other) != boards[1].piece_at(other)
            or played.from_square == other
            or _capture_threats(boards[2], not us).get(then.to_square, 0) >= 100):
        return None
    return {"kind": "away_with_check",
            "better": f"it moves your {_name(before, best.from_square)} away with check, so you "
                      f"have time to save the {_at(before, other)}",
            "arrows": [_arrow(best, "blue"), _arrow(then, "blue")]}


def _loses_castling(before, played, best, pv_after_played) -> Optional[Dict[str, Any]]:
    """Their check makes the king move before it has castled; the better move prevents it."""
    us = before.turn
    after, reply = _reply_to(before, played, pv_after_played)
    if (reply is None or not after.has_castling_rights(us) or not after.gives_check(reply)
            or reply in _after(before, best)[0].legal_moves):
        return None
    there = _after(after, reply)[0]
    moves = list(there.legal_moves)
    if not moves or any(there.piece_type_at(m.from_square) != chess.KING for m in moves):
        return None
    return {"kind": "loses_castling",
            "played": f"{after.san(reply)} makes your king move, so you can't castle any more.",
            "arrows": [_arrow(reply, "red"), _arrow(best, "blue")]}


def _centre_pawn(before, played, best) -> Optional[Dict[str, Any]]:
    """The first moves: a pawn in the middle, and the one played was on the side."""
    us = before.turn
    middle = (chess.E4, chess.D4) if us == chess.WHITE else (chess.E5, chess.D5)
    if (before.fullmove_number > 6 or best.to_square not in middle or before.is_check()
            or before.piece_type_at(best.from_square) != chess.PAWN
            or chess.square_file(best.from_square) != chess.square_file(best.to_square)
            or before.piece_type_at(played.from_square) != chess.PAWN
            or chess.square_file(played.from_square) in (2, 3, 4) or before.is_capture(played)):
        return None
    instead = _after(before, best)[0]
    if _capture_threats(instead, not us).get(best.to_square, 0) >= 100:
        return None
    bishop = chess.square(5 if chess.square_file(best.to_square) == 4 else 2,
                          0 if us == chess.WHITE else 7)

    def stuck(board):
        return not any(board.piece_at(sq) is None for sq in board.attacks(bishop))
    out = (before.piece_at(bishop) == chess.Piece(chess.BISHOP, us)
           and stuck(before) and not stuck(instead))
    return {"kind": "centre_pawn",
            "better": "it puts a pawn in the middle" + (" and lets your bishop out" if out else ""),
            "arrows": [_arrow(best, "blue")]}


def _brings_out(before, played, best, pv_after_played, pv_after_best) -> Optional[Dict[str, Any]]:
    """In the opening: the better move brings out a piece, the move played brought out none."""
    us = before.turn
    home = {chess.KNIGHT: (1, 6), chess.BISHOP: (2, 5)}
    rank = 0 if us == chess.WHITE else 7

    def develops(move):
        files = home.get(before.piece_type_at(move.from_square), ())
        return (chess.square_rank(move.from_square) == rank
                and chess.square_file(move.from_square) in files)
    if (before.fullmove_number > 16 or before.is_check() or not develops(best)
            or before.is_capture(best) or before.gives_check(best) or develops(played)
            or before.is_capture(played) or before.is_castling(played)):
        return None
    after, reply = _reply_to(before, played, pv_after_played)
    if reply is None or after.is_capture(reply) or after.gives_check(reply):
        return None                              # something sharper is going on
    if _capture_threats(_after(before, best)[0], not us).get(best.to_square, 0) > 0:
        return None
    return _castles_next(before, best, pv_after_best) or {
            "kind": "brings_out",
            "better": f"it brings out your {_name(before, best.from_square)}",
            "arrows": [_arrow(best, "blue")]}


def _better_guards(before, played, best, pv_after_played) -> Optional[Dict[str, Any]]:
    """In the stored line they win something the better move would have guarded."""
    us, line = before.turn, list(pv_after_played or [])[:3]
    boards, instead = _after(before, played, line), _after(before, best)[0]
    for ply in (0, 2):
        if len(boards) <= ply + 1:
            break
        take = _parse(boards[ply], line[ply])
        sq = take.to_square
        if (not boards[ply].is_capture(take) or boards[ply].is_en_passant(take)
                or sq in (played.to_square, best.to_square, best.from_square)
                or before.piece_at(sq) is None or before.piece_at(sq).color != us
                or sq in before.attacks(best.from_square)
                or sq not in instead.attacks(best.to_square)
                or before.piece_at(sq) != boards[ply].piece_at(sq)
                or legal_exchange_gain(boards[ply], sq, not us, first_move=take) < 100):
            continue
        # They could take it there too, and would win nothing by it.
        same = next((m for m in instead.legal_moves if m.to_square == sq
                     and instead.is_capture(m) and instead.piece_type_at(m.from_square)
                     == boards[ply].piece_type_at(take.from_square)), None)
        if same is not None and legal_exchange_gain(instead, sq, not us, first_move=same) < 100:
            return {"kind": "guards", "better": f"it guards the {_at(before, sq)}",
                    "arrows": [_arrow(best, "blue"), _arrow(chess.Move(best.to_square, sq), "blue")]}
    return None


def _moves_to_safety(before, played, best) -> Optional[Dict[str, Any]]:
    """The better move rescues a piece they could take; the move played does not."""
    us, kind = before.turn, before.piece_type_at(best.from_square)
    if kind in (chess.PAWN, chess.KING) or before.is_check() or before.is_capture(best):
        return None
    if _capture_threats(before, not us).get(best.from_square, 0) < MIN_THREAT_CP:
        return None
    after, instead = _after(before, played)[0], _after(before, best)[0]
    here = played.to_square if played.from_square == best.from_square else best.from_square
    if (_capture_threats(instead, not us).get(best.to_square, 0) >= 100
            or _capture_threats(after, not us).get(here, 0) < MIN_THREAT_CP):
        return None
    return {"kind": "saves", "better": f"it moves your {chess.piece_name(kind)} to safety",
            "arrows": [_arrow(best, "blue")]}


def _castles_next(before, best, pv_after_best) -> Optional[Dict[str, Any]]:
    """The better move clears the way to castle, and the engine's own line then castles."""
    us, kind = before.turn, before.piece_type_at(best.from_square)
    if kind not in (chess.BISHOP, chess.KNIGHT) or not before.has_castling_rights(us):
        return None
    home = 0 if us == chess.WHITE else 7
    if chess.square_rank(best.from_square) != home:
        return None
    line = _line(before, best, pv_after_best)
    castles = any(san.startswith("O-O") for san in line[1::2])
    ready = any(before.is_castling(m) for m in before.legal_moves)
    if not castles or ready:
        return None
    return {"kind": "castles_next", "better": "it gets your king ready to castle",
            "arrows": [_arrow(best, "blue")]}


_FORK = re.compile(r"forking your \w+ on ([a-h][1-8]) and \w+ on ([a-h][1-8])")


def _answers_it(text: str, before, played, best, pv_after_played) -> Optional[Dict[str, Any]]:
    """The caption says what they do next; the better move is the one that deals with it."""
    after, instead = _after(before, played)[0], _after(before, best)[0]
    reply = _parse(after, (list(pv_after_played or []) or [None])[0])
    if reply is None or after.san(reply).rstrip("+#") not in text:
        return None
    if reply.from_square == best.to_square and before.is_capture(best) and (
            after.is_capture(reply) or after.gives_check(reply)):
        return {"kind": "takes_it_first",
                "better": f"it takes the {_at(before, best.to_square)} before it can play "
                          f"{after.san(reply)}",
                "arrows": [_arrow(best, "blue")]}
    us, mover = before.turn, _name(before, best.from_square)
    fork = _FORK.search(text)
    if fork and chess.square_name(best.from_square) in fork.groups() and reply in instead.legal_moves:
        there = instead.copy(stack=False)
        there.push(reply)
        if reply.to_square not in there.attackers(not us, best.to_square):
            return {"kind": "dodges", "better": f"it gets your {mover} out of that fork",
                    "arrows": [_arrow(reply, "red"), _arrow(best, "blue")]}
    if (after.is_capture(reply) and not fork and reply.to_square != played.to_square
            and reply.to_square not in before.attacks(best.from_square)
            and best.to_square in instead.attackers(us, reply.to_square)
            and reply in instead.legal_moves
            # The better move may have taken or moved what the reply takes.
            and instead.is_capture(reply)
            and legal_exchange_gain(instead, reply.to_square, not us, first_move=reply)
            < legal_exchange_gain(after, reply.to_square, not us, first_move=reply)):
        return {"kind": "guards", "better": f"it guards the {_at(before, reply.to_square)}",
                "arrows": [_arrow(reply, "red"), _arrow(best, "blue")]}
    return None


_PLAYED_SAID = re.compile(r"\b(?:loses to|lets \S+ (?:win|take|attack)|costs you|takes your)\b")


def _overpromises(text: str, before, best) -> bool:
    """The caption says the better move takes a free piece, or that taking comes out ahead."""
    said = _TAKES.search(text)
    if said is None or not before.is_capture(best) or before.is_en_passant(best):
        return False
    gain = legal_exchange_gain(before, best.to_square, before.turn, first_move=best)
    if said.group("free"):
        return gain < max(MIN_THREAT_CP, _worth(before, best.to_square) - 100)
    return True


def _misses_the_point(text: str, before: chess.Board, played_san: str, best_san: Optional[str],
                      pv_after_played: Sequence[str], pv_after_best: Sequence[str]) -> bool:
    """The caption says the better move attacks something, and that is not the real threat."""
    said = _ATTACKS.search(text)
    played, best = _parse(before, played_san), _parse(before, best_san)
    if said is None or played is None or best is None:
        return False
    square = chess.parse_square(said.group(1))
    if _answers_it(text, before, played, best, pv_after_played):
        return True
    real = _better_attacks(before, best, pv_after_best)
    if real:
        return said.group(1) not in real["squares"]
    after = _after(before, best)[0]
    if _gets_trapped(before, played, best, pv_after_played):
        return True                              # a pawn is not why a queen was lost
    if not after.is_check():
        return False
    # A check is answered first, so what else it hits only counts if it is taken next.
    boards = _after(before, best, _line(before, best, pv_after_best))
    return len(boards) < 3 or boards[2].piece_at(square) == after.piece_at(square)


# "You attack e6 more often than they defend it": only when taking there wins something.
_COUNT = re.compile(r" You attack ([a-h][1-8]) more often than they defend it\."
                    r"(?: That is how a weak pawn falls\.)?")


def _tidy(text: str, before: chess.Board, best: Optional[chess.Move]) -> str:
    """The caption without the general advice that does not fit this position."""
    if _LATE.search(text) and not _late_in_the_game(before):
        text = _LATE.sub("", text)
    count = _COUNT.search(text)
    if count and best is not None:
        square = chess.parse_square(count.group(1))
        after = _after(before, best)[0]
        wins = (best.to_square == square
                or _capture_threats(before, before.turn).get(square, 0) >= 100
                or _capture_threats(after, before.turn).get(square, 0) >= 100)
        if not wins:
            text = _COUNT.sub("", text)
    return text.strip()


# "Your rook comes straight back to e8. The move loses time."
_BACK = re.compile(r"^(?:\S+(?: or \S+)* chases the \w+ away, so it goes back to [a-h][1-8]\."
                   r"|Your \w+ (?:comes straight back to|was better on) [a-h][1-8]\.) The move loses time\.\s*")


def _came_back_at_once(before, played, best, pv_after_played, better: Optional[Dict]) -> bool:
    """One move there, the next move home, nothing taken: the time really was lost."""
    line = list(pv_after_played or [])
    boards = _after(before, played, line[:2])
    if len(boards) < 3 or before.is_capture(played) or _name(before, played.from_square) == "king":
        return False
    home = _parse(boards[1], line[1])
    if home.from_square != played.to_square or home.to_square != played.from_square:
        return False
    # A check that had to be tried is not the point when something better was there.
    return not (before.gives_check(played) and better)


def _then(reason: Dict[str, Any]) -> str:
    """What the better move does about it, when the reason is about the move played."""
    return f" \u2014 {reason['then']}" if reason.get("then") else ""


def _only_the_better_move(before, played, best, reason: Optional[Dict[str, Any]]) -> str:
    """The whole caption of a mistake about which nothing else was said."""
    best_san = before.san(best)
    if reason and not reason.get("better"):
        lead = (f"You played {before.san(played)}. "
                if reason["kind"] in (
                    "a_move_late", "loses_castling", "loses_a_move", "taking_is_mate") else "")
        return f"{lead}{reason['played']} {best_san} was better{_then(reason)}."
    why = f" — {reason['better']}" if reason else ""
    return f"You played {before.san(played)}; {best_san} was stronger{why}."


# True of the position, and not why the move was a mistake: "Your rook on f1 has very
# little room" on a card about h3.
_BESIDE = re.compile(
    r" ?(?:Your \w+ on (?P<sq>[a-h][1-8]) (?:has very little room|is out alone — your other "
    r"pieces haven't joined the fight|is alone in opponent territory with no defender)"
    r"|Your king on [a-h][1-8] has lost \d of its pawn shelter"
    r"|Their rooks can see each other; yours cannot yet"
    r"|The [a-h]-file is open and opponent's \w+ controls it"
    r"|\d+ of your pieces are still on your side of the board)\.")


def _drop_what_is_beside_the_point(text: str, *, fen_before, played_san, best_san,
                                   pv_after_played, pv_after_best, last_capture=None):
    """(caption, arrows or None) without a fact that has nothing to do with the mistake."""
    found = _BESIDE.search(text)
    if not found:
        return text, None
    before = chess.Board(fen_before)
    played, best = _parse(before, played_san), _parse(before, best_san)
    if played is None or best is None or played == best:
        return text, None
    facts = dict(fen_before=fen_before, played_san=played_san, best_san=best_san,
                 pv_after_played=pv_after_played, pv_after_best=pv_after_best,
                 last_capture=last_capture)
    mine, better = before.san(played), before.san(best)
    rest = re.sub(r"\s+", " ", _BESIDE.sub("", text)).strip()
    # "Ng6. Rxf1+ was better — it trades rooks." reads as two moves in a row.
    rest = re.sub(rf"^{re.escape(mine)}\. (?={re.escape(better)} was better)", "", rest)
    rest = re.sub(rf"(?<=\.) {re.escape(mine)}\.$", "", rest)
    if rest == f"{better} was better.":
        rest = f"You played {mine}; {better} was stronger."
    if not rest or rest == f"{mine}.":
        rest = f"You played {mine}; {better} was stronger."
    filled, arrows = _fill_a_bare_card(rest, **facts)
    if filled == rest and _BARE.match(rest) and found["sq"] and (
            chess.parse_square(found["sq"]) == played.to_square):
        return text, None                        # the move put the piece there: that is why
    return filled, arrows


# Both moves take the same man, so what it is and what it attacked tell them apart by
# nothing: what differs is which piece takes.
_BOTH_TAKE = re.compile(
    r" was (?P<how>better|stronger|the stronger move here)(?: —|:)? ?"
    r"(?:it (?:captures|takes|wins the pawn|clears)[^.]*)?\."
    r"(?: Removing the attacker beats reactively adding a defender\."
    r"| Before every move, look for a free piece to take — being a piece up makes everything"
    r" easier\.)?")


def which_piece_takes(before: chess.Board, played, best) -> Optional[str]:
    """"take with your rook, not your queen", when both moves take the same man."""
    if (played is None or best is None or played == best or played.to_square != best.to_square
            or not before.is_capture(played) or not before.is_capture(best)):
        return None

    def piece(move):
        name = _name(before, move.from_square)
        if name != _name(before, other[move].from_square):
            return f"your {name}"
        if name == "pawn":
            return f"your {chess.FILE_NAMES[chess.square_file(move.from_square)]}-pawn"
        return f"your {name} on {chess.square_name(move.from_square)}"

    other = {played: best, best: played}
    words = f"take with {piece(best)}, not {piece(played)}"
    if before.gives_check(best) and not before.gives_check(played):
        words += ", because that comes with check"
    return words


def _settle_same_capture(text: str, *, fen_before, played_san, best_san, pv_after_played,
                         pv_after_best, last_capture=None) -> str:
    """Two ways to take the same man: say which piece should take."""
    before = chess.Board(fen_before)
    played, best = _parse(before, played_san), _parse(before, best_san)
    words = which_piece_takes(before, played, best)
    if words is None:
        return text
    if words.endswith("with check"):
        text = re.sub(r" \S+ took without the check, so the opponent has time to organise\.",
                      "", text)
    mine, better = before.san(played), before.san(best)
    if text.startswith("You missed a free piece:"):
        return f"You played {mine}; {better} was stronger — {words}."
    at = re.search(rf"(?<!\S){re.escape(better)}(?={_BOTH_TAKE.pattern})", text)
    if at is None:
        return text
    return text[:at.end()] + _BOTH_TAKE.sub(
        lambda m: f" was {'stronger' if 'stronger' in m['how'] else 'better'} — {words}.",
        text[at.end():], count=1)


# "The attack that follows is worth more than the pawn you lose", of a piece that comes
# straight back.
_SACRIFICE = re.compile(
    r" — it sacrifices your \w+ to break open the pawn shield in front of their king\. The "
    r"attack that follows is worth more than the \w+ you lose\."
    r"| — it sacrifices your \w+ to open up a strong attack — the attack is worth more than "
    r"the \w+ here\.")


def _what_the_sacrifice_is(before, best, line, boards) -> Optional[str]:
    """The stored line's own account of a piece put where it can be taken, or None.

    "Sacrifice" is only said when the line takes the piece and it does not come
    back: 10 of 20 such cards had a line that never took it at once (R152)."""
    us, mine = before.turn, _name(before, best.from_square)
    took = _at(before, best.to_square)
    first = _parse(boards[0], line[0]) if line else None
    if first is None:
        return f" — it takes the {took}."
    if first.to_square != best.to_square:
        return (f" — it takes the {took}, and their best reply is "
                f"{_plain_san(boards[0], line[0])}, not taking your {mine}.")

    def ahead(board):
        return (_material(board, us) - _material(board, not us)
                - _material(before, us) + _material(before, not us))

    mine_moved = range(2, len(boards), 2)        # the boards after each of our moves
    back = next((i for i in mine_moved if all(ahead(boards[j]) >= 0 for j in mine_moved if j >= i)),
                None)
    if back is None or back > 4:
        return None
    win = _parse(boards[back - 1], line[back - 1])
    if not boards[back - 1].is_capture(win) or boards[back - 1].is_en_passant(win):
        return None
    way = " and ".join(_plain_san(boards[i], line[i]) for i in range(1, back - 1, 2))
    return (f" — you give up your {mine}, but it comes back: after {_plain_san(boards[0], line[0])}"
            + (f", {way} comes first, and then " if way else ", ")
            + f"{_plain_san(boards[back - 1], line[back - 1])} takes the "
              f"{_at(boards[back - 1], win.to_square)}.")


def _settle_sacrifice(text: str, *, fen_before, played_san, best_san, pv_after_played,
                      pv_after_best, last_capture=None):
    """(caption, arrows or None): a piece given up and won straight back is no sacrifice."""
    before = chess.Board(fen_before)
    best = _parse(before, best_san)
    if best is None or not _SACRIFICE.search(text):
        return text, None
    line = _line(before, best, pv_after_best)
    boards = _after(before, best, line)

    def plain():
        words = _what_the_sacrifice_is(before, best, line, boards)
        return (text, None) if words is None else (
            _SACRIFICE.sub(lambda _: words, text), [_arrow(best, "blue")])

    if len(boards) < 5:
        return plain()
    back, check, take = (_parse(boards[i], line[i]) for i in (0, 1, 3))
    us = before.turn
    won = (_material(boards[4], us) - _material(boards[4], not us)
           - _material(before, us) + _material(before, not us))
    if (back.to_square != best.to_square or not boards[1].gives_check(check)
            or not boards[3].is_capture(take) or take.from_square != check.to_square
            or won < 100 or legal_exchange_gain(
                boards[3], take.to_square, us, first_move=take)
            < _worth(boards[3], take.to_square)):
        return plain()
    words = (f" — after {boards[0].san(back)}, {boards[1].san(check)} gives check and then "
             f"{boards[3].san(take).rstrip('+#')} takes the {_at(boards[3], take.to_square)}.")
    if won < 200:
        words += " You come out a pawn ahead."
    return _SACRIFICE.sub(words, text), [_arrow(best, "blue"), _arrow(check, "blue"),
                                         _arrow(take, "green")]


# A card that only names the better move: "Nd5 was a mistake. h4 was better."
_BARE = re.compile(
    r"^(?:(?P<grade>(?P<san>\S+) (?:was|is) (?:a (?:\w+ )?mistake|an inaccuracy"
    r"|the mistake here|not the best move))\. (?P<b1>\S+) was better\."
    r"|You played \S+; (?P<b2>\S+) was (?:stronger|the stronger move here)\.)$")


def _fill_a_bare_card(text: str, *, fen_before, played_san, best_san, pv_after_played,
                      pv_after_best, last_capture=None):
    """(caption, arrows or None): the reason the board proves, on a card that gives none."""
    said = _BARE.match(text.strip())
    if text.strip() and not said:
        return text, None
    before = chess.Board(fen_before)
    played, best = _parse(before, played_san), _parse(before, best_san)
    if played is None or best is None or played == best:
        return text, None
    grade = (said["grade"] if said else None) or f"You played {before.san(played)}"
    reason = proved_reason(fen_before, played_san, best_san, pv_after_played, pv_after_best,
                           last_capture)
    if reason and _same_either_way(reason, before, played, best):
        return text, None
    if reason and reason.get("better"):
        lead = f"{grade}. " if said and said["grade"] else ""
        return f"{lead}{before.san(best)} was better — {reason['better']}.", reason["arrows"]
    if reason:
        return (f"{grade}. {reason['played']} {before.san(best)} was better{_then(reason)}.",
                reason["arrows"])
    if not said or len(list(pv_after_played or [])) < 3:
        return text, None
    follows = _what_follows(before, played, best, pv_after_played, pv_after_best)
    if not follows or not follows[1]:
        return text, None
    # Only when the better move does not lose the same man.
    instead, theirs = set(), chess.Board(fen_before)
    theirs.push(best)
    for san in _line(before, best, pv_after_best):
        move = _parse(theirs, san)
        if move is None:
            break
        if theirs.turn != before.turn and theirs.is_capture(move):
            instead.add(move.to_square)
        theirs.push(move)
    boards = _after(before, played, list(pv_after_played)[:3])
    hits = {m.to_square for b, s in zip(boards[0::2], list(pv_after_played)[0::2])
            if (m := _parse(b, s)) is not None and b.is_capture(m)}
    if hits & instead:
        return text, None
    ends, us = _after(before, played, list(pv_after_played))[-1], before.turn
    if (_material(before, us) - _material(before, not us)
            - _material(ends, us) + _material(ends, not us)) < 100:
        return text, None                        # we win it straight back
    reply = _parse(boards[0], list(pv_after_played)[0])
    words = follows[0]
    if said["grade"]:
        words = f"{said['grade']}. It{words[len(before.san(played)):]}"
    return (f"{words} {before.san(best)} was better.",
            [_arrow(reply, "red"), _arrow(best, "blue")])


# Past this, in centipawns, a game is clearly won or lost; past MATE it is a
# forced mate, which is its own lesson and never "changed little".
DECIDED_CP, MATE_SCORE_CP, LITTLE_CP = 450, 9000, 300
# A mate further off than this is the engine's, not a student's: a deeper look
# often finds one after both moves.
NEAR_MATE_MOVES = 5


def what_each_move_leaves(row: Dict[str, Any], user_color: str):
    """(better move, move played) in centipawns from the player's side, or (None, None).

    `eval_after` changes sides at mate scores: for some Black moves it is the
    mover's, not White's (measured 2026-12-07; on those rows cp_loss is 0). So
    a mate is read from `mate_info`, which is always White's and signed, and a
    score is used only when cp_loss tells the same story.
    """
    from services.mate_state import is_mate_related
    before, after, loss = row.get("eval_before"), row.get("eval_after"), row.get("cp_loss")
    if before is None or after is None or not loss or loss <= 0:
        return None, None
    side = 1 if user_color == "white" else -1
    if not is_mate_related(row):
        better, played = side * before, side * after
        # cp_loss is capped and measured from the best move, so it need not be
        # the exact difference; it must not change who is clearly ahead.
        for edge in (DECIDED_CP, -DECIDED_CP):
            if (played >= edge) != (better - loss >= edge):
                return None, None
        return better, played
    info = row.get("mate_info")
    if not isinstance(info, dict) or info.get("after") == 0:
        return None, None
    out = []
    for mate, score in ((info.get("before"), before), (info.get("after"), after)):
        if mate:
            out.append(side * (1 if mate > 0 else -1) * max(MATE_SCORE_CP, 10_000 - 10 * abs(mate)))
        elif abs(score) < MATE_SCORE_CP:
            out.append(side * score)
        else:
            return None, None            # a mate score, and nothing to say whose
    return out[0], out[1]


def already_decided(caption: Optional[str], better: Optional[int], played: Optional[int],
                    *, played_san: str = "", best_san: Optional[str] = None) -> Optional[str]:
    """A card with no reason to give, in a game both moves leave won (or lost).

    `better` and `played` are what the two moves leave, from the mover's side.
    """
    text = (caption or "").strip()
    if better is None or played is None or (text and not _BARE.match(text)):
        return None
    if not text:
        if not best_san or best_san == played_san:
            return None
        text = f"You played {played_san}; {best_san} was stronger."
    # A mate score on one side only is a long mate here: mate_on_the_card has
    # already spoken for the short ones.
    if max(abs(better), abs(played)) < MATE_SCORE_CP and better - played > LITTLE_CP:
        return None
    if min(better, played) >= DECIDED_CP:
        return f"{text} You were still winning after both moves, so this changed little."
    if max(better, played) <= -MATE_SCORE_CP:
        return f"{text} You were already being mated, so this changed little."
    if max(better, played) <= -DECIDED_CP:
        return f"{text} You were losing after both moves, so this changed little."
    return None


# Reasons too small to leave on a card whose move let a forced mate go.
_SMALL_BESIDE_MATE = re.compile(
    r"out of danger|gives check, forcing|comes straight back|was better on|runs into|come in with check"
    r"|keeps checking|passed pawn with check")


def mate_on_the_card(caption: Optional[str], better: Optional[int], played: Optional[int], *,
                     fen_before: str, played_san: str, best_san: Optional[str],
                     pv_after_played: Sequence[str] = ()):
    """(caption, arrows) when the engine saw a forced mate and the card does not say so."""
    text = (caption or "").strip()
    if "mate" in text or "draw" in text:
        return None
    try:
        before = chess.Board(fen_before)
    except ValueError:
        return None
    mine, best = _parse(before, played_san), _parse(before, best_san)
    if mine is None or best is None or mine == best:
        return None
    if _after(before, best)[0].is_checkmate() and not _after(before, mine)[0].is_checkmate():
        return (f"You missed checkmate: {best_san} ends the game at once.",
                [_arrow(best, "blue")])
    if better is None or played is None:
        return None
    silent = not text or _BARE.match(text) or _SMALL_BESIDE_MATE.search(text)
    near = (10_000 - max(abs(better), abs(played))) // 10 <= NEAR_MATE_MOVES
    if better >= MATE_SCORE_CP and abs(played) < MATE_SCORE_CP:
        if near:
            rest = " You were still winning." if played >= DECIDED_CP else ""
            return f"You missed a forced mate: {best_san} starts it.{rest}", [
                _arrow(best, "blue")]
        if played < 100 and silent:
            return (f"You were winning. {best_san} starts a forced mate, and after "
                    f"{played_san} the win is gone."), [_arrow(best, "blue")]
    reply = _parse(_after(before, mine)[0], (list(pv_after_played or []) or [None])[0])
    # A long mate is said too when the card has nothing about the move played.
    unsaid = reply is not None and played_san not in text
    if (near or unsaid) and played <= -MATE_SCORE_CP and abs(better) < MATE_SCORE_CP:
        if reply is None:
            return f"{played_san} lets them force mate. {best_san} was better.", [
                _arrow(best, "blue")]
        name = _after(before, mine)[0].san(reply)
        return (f"{played_san} lets them force mate, and {name} starts it. {best_san} was better.",
                [_arrow(reply, "red"), _arrow(best, "blue")])
    return None


def still_mates_but_missed_one(*, fen_before: str, played_san: str, best_san: Optional[str],
                               mate_info: Optional[Dict[str, Any]], user_color: str):
    """(caption, arrows) when the move keeps a forced mate and checkmate was on the board.

    The grade may stay good: the win is still forced. The lesson may not stay
    unsaid: 22 of 25 such cards read only "Wins by force" (R152). `mate_info`
    is White's and signed; without it nothing is claimed."""
    after = mate_info.get("after") if isinstance(mate_info, dict) else None
    if not after or (after > 0) != (user_color == "white"):
        return None
    try:
        before = chess.Board(fen_before)
    except ValueError:
        return None
    mine, best = _parse(before, played_san), _parse(before, best_san)
    if mine is None or best is None or mine == best:
        return None
    if not _after(before, best)[0].is_checkmate() or _after(before, mine)[0].is_checkmate():
        return None
    return (f"{before.san(mine)} still wins, but {before.san(best).rstrip('#')} was checkmate at "
            "once. Look at every check first: one of them can end the game.",
            [_arrow(best, "blue")])


_CALLED_A_MISTAKE = r"(?:was|is) an? (?:\w+ )?(?:mistake|blunder|inaccuracy)"


def no_mistake_on_a_good_move(caption: Optional[str], played_san: str,
                              better_san: Optional[str]) -> Optional[str]:
    """The words of a card whose grade is good, without calling the move a mistake.

    The grade is softened for the student's level; the words kept the engine's
    own, so 317 cards showed "good" over "was a small mistake" (R152). None when
    nothing changes."""
    text = (caption or "").strip()
    mine = re.escape(played_san)
    said = re.search(rf"(?<!\S){mine} {_CALLED_A_MISTAKE}(?P<why> — [^.]*)?\.(?: |$)", text)
    if not said:
        return None
    lead, rest, why = text[:said.start()], text[said.end():], said["why"]
    if why and why.startswith(" — you "):
        out = f"{lead}You {why[7:]}. {rest}"             # "You moved the knight that ..."
    elif why and why.startswith(" — it "):
        out = f"{lead}{played_san} {why[6:]}. {rest}"    # "e5 drops the pawn after dxe5."
    elif better_san and rest.startswith(f"{better_san} was better"):
        out = (f"{lead}You played {played_san}; {better_san} was stronger"
               f"{rest[len(better_san) + len(' was better'):]}")
    elif rest.startswith("It "):                         # "It loses to Rd8."
        out = f"{lead}{played_san} {rest[3:]}"
    elif (lead + rest).strip():
        out = lead + rest
    elif better_san:
        out = f"You played {played_san}; {better_san} was stronger."
    else:
        return None
    return out.strip()


_GRADE_IN_WORDS = {"blunder": "was a big mistake", "serious": "was a bad mistake",
                   "mistake": "was a mistake", "inaccuracy": "was a small mistake"}


def words_of_the_grade(caption: Optional[str], played_san: str, grade: str) -> Optional[str]:
    """The card's words with the size of the mistake its grade gives, or None.

    The words came from a scale of their own, so one card could be graded a
    mistake and read "was a small mistake" (R153: 342 student cards in 466 games)."""
    said = _GRADE_IN_WORDS.get(grade)
    if not said or not caption:
        return None
    new = re.sub(rf"(?<!\S){re.escape(played_san)} was a (?:big |bad |small )?mistake\b",
                 lambda _: f"{played_san} {said}", caption, count=1)
    return new if new != caption else None


_SAYS_IT_ALREADY = re.compile(
    r"\b(winning|losing|this won|being mated|changed little|change much|draw|stalemate)\b", re.I)
_SAYS_WHICH_WAS_BETTER = re.compile(r"\b(was better(?! on [a-h][1-8]\.)|was stronger|stronger move)\b")


def they_missed_mate(best_san: Optional[str], *, fen_before: str, played_san: str,
                     before_cp: Optional[int], after_cp: Optional[int],
                     loss: Optional[int]):
    """(caption, arrows) for an opponent's move that let a forced mate go.

    The scores are White's, and at mate scores one can be the mover's, so the
    loss has to tell the same story.
    """
    if before_cp is None or after_cp is None or (loss or 0) < MATE_SCORE_CP // 2:
        return None
    if abs(before_cp) < MATE_SCORE_CP or abs(after_cp) >= MATE_SCORE_CP:
        return None
    board = chess.Board(fen_before)
    best, mine = _parse(board, best_san), _parse(board, played_san)
    if best is None or best == mine or (before_cp > 0) != (board.turn == chess.WHITE):
        return None
    if _after(board, best)[0].is_checkmate():
        said = f"Your opponent missed checkmate: {board.san(best).rstrip('#')} ended the game."
    else:
        said = f"Your opponent missed a forced mate: {board.san(best)} starts it."
    return (f"{said} You got another chance. Before you move, look at every check they have.",
            [_arrow(best, "red")])


def it_was_already_decided(caption: Optional[str], better: Optional[int],
                           played: Optional[int]) -> Optional[str]:
    """The same card, told that the game was won (or lost) either way.

    "You were already being mated" only when the saved engine had the mate
    before the move; otherwise the saved score proves losing, and no more.
    """
    text = (caption or "").strip()
    if not text or better is None or played is None or _SAYS_IT_ALREADY.search(text):
        return None
    if better <= -MATE_SCORE_CP and played <= -MATE_SCORE_CP:
        extra = "You were already being mated, so this changed little."
    elif max(better, played) <= -DECIDED_CP:
        extra = "You were already losing here."
    elif min(better, played) >= DECIDED_CP:
        extra = "You were still winning."
    else:
        return None
    said = re.split(r"(?<=[.!?])\s+", text)
    at = next((i for i, s in enumerate(said) if _SAYS_WHICH_WAS_BETTER.search(s)), 0)
    while at + 1 < len(said) and said[at + 1].startswith("It "):
        at += 1                         # "It wins the queen." belongs to the move before it
    return " ".join(said[:at + 1] + [extra] + said[at + 1:])


def a_stalemate_trap(*, fen_before: str, played_san: str, best_san: Optional[str],
                     pv_after_played: Sequence[str] = ()):
    """(caption, arrows) when their reply takes a man and taking back is stalemate."""
    try:
        before = chess.Board(fen_before)
    except ValueError:
        return None
    mine, best = _parse(before, played_san), _parse(before, best_san)
    if mine is None or best is None or mine == best:
        return None
    board = _after(before, mine)[0]
    reply = _parse(board, (list(pv_after_played or []) or [None])[0])
    if reply is None or not board.is_capture(reply):
        return None
    name, prize = board.san(reply), board.piece_at(reply.to_square)
    board = _after(board, reply)[0]
    back = [m for m in board.legal_moves if m.to_square == reply.to_square]
    if not back or prize is None or not all(_after(board, m)[0].is_stalemate() for m in back):
        return None
    return (f"{played_san} lets {name} take your {chess.piece_name(prize.piece_type)}, and taking "
            f"back is stalemate, so the game would be a draw. {best_san} was better.",
            [_arrow(reply, "red"), _arrow(best, "blue")])


def _same_either_way(reason, before, played, best) -> bool:
    """Both moves take the same man, so taking it does not tell them apart."""
    return bool(reason.get("better")) and before.is_capture(played) and (
        played.to_square == best.to_square)


# "it puts your rook on a line where none of your own pawns are in the way."
_LINE = re.compile(r"(?: —|:) it puts your (?:rook|queen) on a line where none of your own pawns "
                   r"are in the way\.")


def _on_a_new_line(before: chess.Board, best: chess.Move) -> Optional[str]:
    """The rook reaches a file free of its own pawns, and was not on one."""
    us, after = before.turn, _after(before, best)[0]
    if before.piece_type_at(best.from_square) != chess.ROOK or before.is_capture(best):
        return None

    def mine(square: int) -> int:
        return len(after.pieces(chess.PAWN, us)
                   & chess.SquareSet(chess.BB_FILES[chess.square_file(square)]))
    was, now = chess.square_file(best.from_square), chess.square_file(best.to_square)
    if was == now or mine(best.to_square):
        return None
    name = chess.FILE_NAMES[now]
    other = [sq for sq in after.pieces(chess.ROOK, us)
             if chess.square_file(sq) == now and sq != best.to_square
             and sq in after.attacks(best.to_square)]
    if other:
        return f"it puts both your rooks on the {name}-file"
    if not mine(best.from_square):
        return None                              # it was on such a line already
    theirs = after.pieces(chess.PAWN, not us) & chess.SquareSet(chess.BB_FILES[now])
    return (f"it puts your rook on the {name}-file, and none of your pawns is in its way"
            if theirs else f"it puts your rook on the open {name}-file")


def _settle_open_line(text: str, *, fen_before, played_san, best_san, pv_after_played,
                      pv_after_best, last_capture):
    """(caption, arrows or None): an open line is the reason only when nothing more is proved."""
    line = _LINE.search(text)
    if not line:
        return text, None
    before = chess.Board(fen_before)
    played, best = _parse(before, played_san), _parse(before, best_san)
    if played is None or best is None:
        return text, None
    reason = _better_reason(before, played, best, pv_after_played, pv_after_best, last_capture)
    why = reason["better"] if reason else _on_a_new_line(before, best)
    arrows = reason["arrows"] if reason else [_arrow(best, "blue")]
    sep = line.group(0)[:line.group(0).index(" it puts")]
    return _LINE.sub(f"{sep} {why}." if why else ".", text), arrows


# "You reposition the king; a more active try was available here." says nothing,
# and "You finally play Be7 ... Good." is praise on a card that calls it a mistake.
_SAYS_NOTHING = re.compile(
    r"^(?:You reposition the \w+; a more active try was available here\.|You take the \w+\."
    r"|You finally play .* Good\.)$")


def _name_the_better_move(text: str, *, fen_before, played_san, best_san, pv_after_played,
                          pv_after_best, last_capture) -> str:
    """A mistake's caption always says which move was better."""
    before = chess.Board(fen_before)
    played, best = _parse(before, played_san), _parse(before, best_san)
    if not text.strip() or played is None or best is None or played == best:
        return text
    move = before.san(best).rstrip("+#")
    if (re.search(rf"(?<![\w]){re.escape(move)}(?![\w=])", text)
            or re.search(r"\b(?:was|would have been) (?:the )?(?:better|stronger)\b", text)):
        return text                              # it names one already
    reason = proved_reason(fen_before, played_san, best_san, pv_after_played, pv_after_best,
                           last_capture)
    if _SAYS_NOTHING.match(text.strip()):
        return _only_the_better_move(before, played, best, reason)
    why = f" — {reason['better']}" if reason and reason.get("better") else ""
    return f"{text.strip()} {before.san(best)} was better{why}."


def _settle_going_back(text: str, *, fen_before, played_san, best_san, pv_after_played,
                       pv_after_best, last_capture) -> str:
    """Keep "the move loses time" only when that is what went wrong."""
    said = _BACK.match(text)
    if not said and text.strip():
        return text
    before = chess.Board(fen_before)
    played, best = _parse(before, played_san), _parse(before, best_san)
    if played is None or best is None or played == best:
        return text
    reason = proved_reason(fen_before, played_san, best_san, pv_after_played, pv_after_best,
                           last_capture)
    if not said:
        return _only_the_better_move(before, played, best, reason)
    better = reason if reason and reason.get("better") else None
    rest = text[said.end():]
    best_san = before.san(best)
    if _came_back_at_once(before, played, best, pv_after_played, better):
        return text if best_san.rstrip("+#") in rest else f"{text.strip()} {best_san} was better."
    return rest or _only_the_better_move(before, played, best, reason)


# What the caption says their reply does. "loses to Y+" was written for any check.
_LOSES_TO = r"(?P<loses> loses to (?P<y1>\S+?)\.(?= |$))"
_FORKS = (r"(?P<forks> allows (?P<y2>\S+) forking your \w+ on (?P<f1>[a-h][1-8]) and \w+ on "
          r"(?P<f2>[a-h][1-8])\.(?= |$))")
_SHARE_A_LINE = (" When two of your pieces share a line, ask what happens if the front one must "
                 "move.")
_SKEWERS = (r"(?P<skewers> allows (?P<y3>\S+), skewering your \w+ on (?P<s1>[a-h][1-8]) — when it "
            r"moves, your \w+ on (?P<s2>[a-h][1-8]) goes too\."
            r"(?: \S+ covers [a-h][1-8]\.)?"
            r"(?P<tip> \S+ was better[^.]*\.)?"
            r"(?: When two of your pieces share a line, ask what happens if the front one must "
            r"move\.)?)")


def _takes_net(before, boards) -> int:
    """What they are ahead by, from before our move to after their second reply."""
    us, end = before.turn, boards[3]
    return ((_material(before, us) - _material(before, not us))
            - (_material(end, us) - _material(end, not us)))


def _what_follows(before, played, best, pv_after_played, pv_after_best):
    """(sentence about their stored reply, is it bad for us), all of it on the board."""
    us, line = before.turn, list(pv_after_played or [])
    boards = _after(before, played, line[:3])
    if len(boards) < 2:
        return None
    after, reply = boards[0], _parse(boards[0], line[0])
    san, reply_san = before.san(played), after.san(reply)
    check = " with check" if after.gives_check(reply) else ""
    lead = f"{san} loses to {reply_san}."
    if reply_san.endswith("#"):
        return lead, True
    # What the reply itself wins.
    target, gain, traded = reply.to_square, 0, False
    if after.is_capture(reply) and not after.is_en_passant(reply):
        traded = len(boards) > 2 and _parse(boards[1], line[1]).to_square == target
        gain = legal_exchange_gain(after, target, not us, first_move=reply)
        if target == played.to_square:
            gain -= _worth(before, target)
        if traded and len(boards) > 3:
            gain = min(gain, _takes_net(before, boards))
    if len(boards) > 3:
        then, at = _parse(boards[2], line[2]), boards[2]
        hit, more = at.piece_at(then.to_square), 0
        if hit is not None and hit.color == us and not at.is_en_passant(then):
            more = legal_exchange_gain(at, then.to_square, not us, first_move=then)
            if then.to_square == played.to_square:
                more -= _worth(before, then.to_square)
            ours = _parse(boards[1], line[1])
            if (ours.to_square == then.to_square and boards[1].is_capture(ours)
                    and _takes_net(before, boards) < 200):
                more = 0                         # they are only taking back
        if more > max(gain, 99) and _takes_net(before, boards) >= max(gain, 0) + 100:
            # What it cost them: "That is your queen for their rook."
            mine, theirs = at.piece_type_at(then.to_square), None
            if boards[1].is_capture(ours):
                if not after.is_capture(reply):
                    theirs = boards[1].piece_type_at(ours.to_square)
            elif len(line := list(pv_after_played)) > 3:
                fourth = _parse(boards[3], line[3])
                if fourth is not None and fourth.to_square == then.to_square:
                    theirs = boards[3].piece_type_at(then.to_square)
            tail = ""
            if theirs == mine != chess.PAWN:
                tail = f" The {chess.piece_name(mine)}s are traded."
            elif theirs and theirs != chess.PAWN and mine in (chess.ROOK, chess.QUEEN):
                tail = f" That is your {chess.piece_name(mine)} for their {chess.piece_name(theirs)}."
            return (f"{lead} After {_plain_san(boards[1], line[1])}, "
                    f"{at.san(then).rstrip('+#')} takes your {_at(at, then.to_square)}.{tail}"), True
        prey = [sq for sq in boards[3].attacks(then.to_square)
                if (p := boards[3].piece_at(sq)) is not None and p.color == us
                and p.piece_type != chess.KING
                and _worth(boards[3], sq) > _worth(boards[3], then.to_square)]
        if check and at.gives_check(then) and prey and legal_exchange_gain(
                boards[3], then.to_square, us) <= 0 and hit is None:
            return (f"{lead} After {_plain_san(boards[1], line[1])}, "
                    f"{at.san(then).rstrip('+#')} attacks your king and your "
                    f"{_at(boards[3], max(prey, key=lambda sq: _worth(boards[3], sq)))}."), True
    if after.is_capture(reply) and not after.is_en_passant(reply):
        if gain >= 100:
            return f"{san} lets {reply_san} take your {_at(after, target)}{check}.", True
        if traded:
            mine, theirs = _name(after, target), _name(after, reply.from_square)
            if mine == theirs:
                return f"{san} lets them trade {mine}s.", False
            return f"{san} lets them trade their {theirs} for your {mine}.", False
        return f"{san} lets {reply_san} take your {_at(after, target)}{check}.", False
    if check:
        return f"{san} lets {reply_san} come in with check.", False
    return f"{san} lets them play {reply_san}.", False


def _plain_san(board: chess.Board, san: str) -> str:
    return board.san(_parse(board, san)).rstrip("+#")


def _settle_what_follows(text: str, *, fen_before, played_san, best_san, pv_after_played,
                         pv_after_best, last_capture=None):
    """(caption, arrows or None): the claim about their reply, as far as the board bears it out."""
    before = chess.Board(fen_before)
    played, best = _parse(before, played_san), _parse(before, best_san)
    if played is None or best is None or not pv_after_played:
        return text, None
    san = re.escape(before.san(played))
    said = re.search(rf"(?:^|(?<= )){san}(?:{_LOSES_TO}|{_FORKS}|{_SKEWERS})", text)
    if not said:
        return text, None
    line, after = list(pv_after_played), _after(before, played)[0]
    reply = _parse(after, line[0])
    told = said["y1"] or said["y2"] or said["y3"]
    if reply is None or after.san(reply) != told:
        return text, None                        # about some other move: not ours to judge
    then = _after(before, played, line[:3])
    if said["loses"] and len(then) < 4:
        return text, None                        # too little of the line is stored to judge
    taken = len(then) > 2 and _parse(then[1], line[1]).to_square == reply.to_square
    if said["forks"] and not taken:
        return text, None
    if said["skewers"]:
        front, rear = chess.parse_square(said["s1"]), chess.parse_square(said["s2"])
        king = _name(after, front) == "king"
        if not taken and (king or _worth(after, front) >= 500) and _worth(after, rear) >= 300:
            return text, None
    follows = _what_follows(before, played, best, pv_after_played, pv_after_best)
    if follows is None:
        return text, None
    words, bad = follows
    if words in text:
        return text, None
    instead = _line(before, best, pv_after_best)[:3]
    if (not bad and told in instead) or line[:3] == instead:
        words = f"{before.san(played)} was not the best move."   # it comes either way
    tip = said["tip"] or ""
    if said["skewers"]:                          # no skewer, so no lesson about one
        text = text[:said.end()] + text[said.end():].replace(_SHARE_A_LINE, "")
    out = (text[:said.start()] + words + tip + text[said.end():]).strip()
    if said["loses"]:
        return out, None
    if f"{before.san(best)}" not in out:
        reason = proved_reason(fen_before, played_san, best_san, pv_after_played, pv_after_best,
                               last_capture)
        why = f" — {reason['better']}" if reason and reason.get("better") else ""
        out = f"{out} {before.san(best)} was better{why}."
    return out, [_arrow(reply, "red"), _arrow(best, "blue")]


# How often each side attacks the middle is a count, not a reason.
_COUNTS_THE_MIDDLE = re.compile(
    r" ?Opponent attacks the center \d+ times?; you attack it \d+ times?\.")


# As many attackers as defenders wins nothing yet, so it is not the reason.
_ONE_MORE_ATTACKER = re.compile(
    r" ?You attack [a-h][1-8] as often as they defend it\. One more attacker wins it\.")


def _what_the_check_does(before, played, best, pv_after_played, pv_after_best):
    """(sentence, why the better move, arrows) for a reply that only "comes in with check".

    The sentence is None when the check is no worse than after the better move.
    """
    us, line = before.turn, list(pv_after_played or [])[:LINE_MOVES]
    boards = _after(before, played, line)
    san, after, instead = before.san(played), boards[0], _after(before, best)[0]
    reply = _parse(after, line[0])
    reply_san, show = after.san(reply), [_arrow(reply, "red"), _arrow(best, "blue")]
    here, same = boards[1], (reply in instead.legal_moves and instead.gives_check(reply)
                             and instead.piece_at(reply.from_square)
                             == after.piece_at(reply.from_square))
    if len(boards) > 3:
        ours, then, at, end = _parse(here, line[1]), _parse(boards[2], line[2]), boards[2], boards[3]
        ours_san, then_san = _plain_san(here, line[1]), at.san(then).rstrip("+#")
        lead = f"{san} loses to {reply_san}. After {ours_san},"
        hit = at.piece_at(then.to_square)
        prey = [sq for sq in end.attacks(then.to_square)
                if (p := end.piece_at(sq)) is not None and p.color == us
                and p.piece_type != chess.KING and _worth(end, sq) > _worth(end, then.to_square)]
        if at.gives_check(then) and prey and hit is None and legal_exchange_gain(
                end, then.to_square, us) <= 0:
            front = max(prey, key=lambda sq: _worth(end, sq))
            return (f"{lead} {then_san} attacks your king and your {_at(end, front)} at once.",
                    None, show + [_arrow(chess.Move(then.to_square, front), "darkred")])
        if (ours.to_square == reply.to_square == then.to_square and hit is not None
                and _worth(at, then.to_square) - _worth(here, reply.to_square) >= 150):
            return (f"{lead} {then_san} takes your {_at(at, then.to_square)}. That is your "
                    f"{_name(at, then.to_square)} for their {_name(here, reply.to_square)}.",
                    None, show)
        if (hit is not None and hit.color == us and at.piece_type_at(then.from_square)
                == hit.piece_type and hit.piece_type in (chess.ROOK, chess.QUEEN)
                and end.attackers(us, then.to_square)):
            return (f"{san} lets {reply_san} force a trade of {chess.piece_name(hit.piece_type)}s.",
                    None, show)
        trap = _hunts(at, then, end, us)
        if trap is not None:
            return (f"{lead} {then_san} attacks your {_at(end, trap)}, and it has nowhere safe "
                    f"to go.", None, show + [_arrow(then, "darkred")])
    if len(boards) > 2 and after.has_castling_rights(us):
        kept = _after(before, best, _line(before, best, pv_after_best)[:LINE_MOVES])[-1]
        if not boards[2].has_castling_rights(us) and kept.has_castling_rights(us):
            return (f"{san} lets {reply_san} push your king off its square, so you can't castle "
                    f"any more.", None, show)
    if (not same and reply.from_square in after.attacks(played.to_square)
            and reply.from_square in instead.attacks(best.to_square)
            and _capture_threats(instead, us).get(reply.from_square, 0) >= MIN_THREAT_CP):
        theirs = _name(after, reply.from_square)
        if not any(m.from_square == reply.from_square and instead.gives_check(m)
                   for m in instead.legal_moves):
            return (f"{san} attacks the {_at(after, reply.from_square)}, but it gets away with "
                    f"check: {reply_san}.", f"it attacks the {theirs} too, and there is no check",
                    show)
    if not same:
        return None
    there = _after(instead, reply)[0]

    def taker(board):
        return max(((legal_exchange_gain(board, reply.to_square, us, first_move=m), m.from_square)
                    for m in board.legal_moves if m.to_square == reply.to_square), default=None)
    can, could = taker(there), taker(here)
    if can is not None and can[0] >= 0 and could is None:
        mine, theirs = _name(there, can[1]), _name(there, reply.to_square)
        why = (f"then {reply_san} is no good, because your {mine} takes it" if can[0] >= 100 else
               f"then your {mine} can take their {theirs} if it checks on "
               f"{chess.square_name(reply.to_square)}")
        return (f"{san} lets {reply_san} come in with check, and you can't take it.", why,
                show + [_arrow(chess.Move(can[1], reply.to_square), "blue")])
    return None, None, [_arrow(best, "blue")]


def _hunts(board: chess.Board, then: chess.Move, end: chess.Board, us) -> Optional[int]:
    """The dearer piece of ours that `then` attacks and that cannot be saved."""
    if end.is_check() or board.is_capture(then):
        return None
    for target in end.attacks(then.to_square):
        piece = end.piece_at(target)
        if (piece is not None and piece.color == us
                and piece.piece_type not in (chess.PAWN, chess.KING)
                and _worth(end, then.to_square) < _worth(end, target)
                and _no_way_out(end, target, then.to_square, us)):
            return target
    return None


def _same_moves_again(before, played, best, pv_after_played):
    """The engine's own line goes round in a circle after their check: a draw."""
    line = list(pv_after_played or [])
    boards = _after(before, played, line)
    if len(boards) < 8:
        return None
    key = [b.epd() for b in boards]
    # Their check, and the same position four moves on, twice over.
    if not (key[1] == key[5] and key[2] == key[6] and key[3] == key[7]):
        return None
    first, second = boards[0].san(_parse(boards[0], line[0])), boards[2].san(
        _parse(boards[2], line[2]))
    return (f"After {before.san(played)}, they can repeat {first} and {second} again and again, "
            f"so the game is only a draw.", None,
            [_arrow(_parse(boards[0], line[0]), "red"), _arrow(best, "blue")])


def _settle_check(text: str, *, fen_before, played_san, best_san, pv_after_played,
                  pv_after_best, last_capture=None):
    """(caption, arrows or None): "lets Qe6+ come in with check", said as what the check does."""
    if "come in with check" not in text or not pv_after_played:
        return text, None
    before = chess.Board(fen_before)
    played, best = _parse(before, played_san), _parse(before, best_san)
    reply = _parse(_after(before, played)[0], pv_after_played[0]) if played and best else None
    if reply is None:
        return text, None
    san, told = before.san(played), _after(before, played)[0].san(reply)
    said = re.search(rf"(?:{re.escape(san)} lets|You played {re.escape(san)} . it lets) "
                     rf"{re.escape(told)} come in with check\.", text)
    found = said and (_same_moves_again(before, played, best, pv_after_played)
                      or _what_the_check_does(before, played, best, pv_after_played, pv_after_best))
    if not found:
        return text, None
    words, why, arrows = found
    bare = f"{before.san(best)} was better."
    rest = text[said.end():]
    if words is None and rest.startswith(f" {bare[:-1]}"):
        words, rest = f"You played {san};", rest.replace(" was better", " was stronger", 1)
    out = text[:said.start()] + (words or f"{san} was not the best move.") + rest
    if why and bare in out:
        out = out.replace(bare, f"{bare[:-1]} \u2014 {why}.", 1)
    return out, arrows


_WEAK_WHY = re.compile(
    r"(?P<lead>(?P<san>\S+) was (?:better|stronger)) ?(?:\u2014|:) (?P<why>"
    r"it gives check, forcing your opponent to respond"
    r"|it moves your \w+ out of danger"
    r"|it opens the line, and your \w+ can then play (?P<then>\S+) to chase the king on [a-h][1-8]"
    r"|it clears the line for your \w+ to attack [a-h][1-8])\.")


def _passed_pawn(board: chess.Board, square: int, us: chess.Color) -> bool:
    """None of their pawns can stop it: not on its file, not on the ones beside it."""
    file, rank = chess.square_file(square), chess.square_rank(square)
    return not any(abs(chess.square_file(sq) - file) <= 1
                   and (chess.square_rank(sq) > rank if us == chess.WHITE
                        else chess.square_rank(sq) < rank)
                   for sq in board.pieces(chess.PAWN, not us))


def _check_gains(before, best, pv_after_best) -> Optional[Dict[str, Any]]:
    """What a checking move gets: what it takes, or what the next move takes or checks."""
    if not before.gives_check(best):
        return None
    us, line, show = before.turn, _line(before, best, pv_after_best)[:2], [_arrow(best, "blue")]
    boards = _after(before, best, line)
    back = _parse(boards[0], line[0]) if len(boards) > 1 else None
    if before.is_capture(best) and not before.is_en_passant(best) and (
            (back is not None and back.to_square != best.to_square)
            or legal_exchange_gain(before, best.to_square, us, first_move=best) > 0):
        return {"kind": "check_takes", "arrows": show,
                "better": f"it takes the {_at(before, best.to_square)} with check"}
    if before.piece_type_at(best.from_square) == chess.PAWN and _passed_pawn(
            boards[0], best.to_square, us):
        return {"kind": "check_pushes", "arrows": show,
                "better": "it pushes your passed pawn with check"}
    if len(boards) < 3 or back.to_square == best.to_square:
        return None
    then, at = _parse(boards[1], line[1]), boards[1]
    if at.is_capture(then) and not at.is_en_passant(then) and legal_exchange_gain(
            at, then.to_square, us, first_move=then) >= 100:
        return {"kind": "check_takes", "arrows": show + [_arrow(then, "blue")],
                "better": f"it gives check, and then {at.san(then)} wins the "
                          f"{_at(at, then.to_square)}"}
    if at.gives_check(then):
        return {"kind": "check_again", "arrows": show + [_arrow(then, "blue")],
                "better": f"it keeps checking their king: after {boards[0].san(back)}, "
                          f"{at.san(then)} is check again"}
    return None


def _still_true(why: str, then_san: Optional[str], before, played, best):
    """The weak why as the board bears it out, or None."""
    us = before.turn
    after, instead = _after(before, played)[0], _after(before, best)[0]
    if "out of danger" in why:
        if played.from_square == best.from_square:
            return None                          # both moves take it out of danger
        hit = [m for m in after.generate_pseudo_legal_captures()
               if m.to_square == best.from_square]
        return why if hit and (after.is_check() or _capture_threats(after, not us).get(
            best.from_square, 0) >= 100) else None
    if then_san and not instead.is_check():
        ours = _passed(instead)
        then = _parse(ours, then_san)
        if then is None or _exchange_outcome(ours, then) < 0:
            return None                          # it would only lose the piece
        if ours.is_capture(then):
            mine = _name(ours, then.from_square)
            return (f"it opens the line, so your {mine} can take the "
                    f"{_at(ours, then.to_square)}")
        return why
    return why if "clears the line" in why else None


def _exchange_outcome(board: chess.Board, move: chess.Move) -> int:
    """What the exchange there comes to for the side to move, a loss included."""
    prize = _worth(board, move.to_square)
    mover = _worth(board, move.from_square)
    after = _after(board, move)[0]
    lost = legal_exchange_gain(after, move.to_square, after.turn)
    return prize - min(lost, mover) if lost > 0 else prize


def _settle_weak_why(text: str, *, fen_before, played_san, best_san, pv_after_played,
                     pv_after_best, last_capture=None):
    """(caption, arrows or None): a weak "X was better — it ..." said as what X really does."""
    said = _WEAK_WHY.search(text)
    if said is None:
        return text, None
    before = chess.Board(fen_before)
    played, best = _parse(before, played_san), _parse(before, best_san)
    if played is None or best is None or played == best or (
            _parse(before, said["san"]) != best):
        return text, None
    pv_after_played = list(pv_after_played or [])[:LINE_MOVES]
    pv_after_best = list(pv_after_best or [])[:LINE_MOVES]
    kept = _still_true(said["why"], said["then"], before, played, best)
    if "out of danger" in said["why"] and kept and not any(
            before.piece_type_at(sq) == chess.QUEEN
            and before.color_at(sq) != before.turn
            for sq in _after(before, best)[0].attacks(best.to_square)):
        return text, None
    reason = _check_gains(before, best, pv_after_best) or _better_reason(
        before, played, best, pv_after_played, pv_after_best, last_capture)
    better = (reason or {}).get("better")
    if reason and reason["kind"] == "saves":
        better = None                            # that is the weak why itself
    arrows = reason["arrows"] if better else [_arrow(best, "blue")]
    better = better or kept
    if better == said["why"]:
        return text, None
    why = f" \u2014 {better}." if better else "."
    return text[:said.start()] + said["lead"] + why + text[said.end():], arrows


def _say_away_with_check(text: str, *, fen_before, played_san, best_san, pv_after_best, **_):
    """A better move with no why of its own, when it leaves with check and saves the rest."""
    before = chess.Board(fen_before)
    played, best = _parse(before, played_san), _parse(before, best_san)
    bare = best and f"{before.san(best)} was better."
    if played is None or best is None or bare not in text:
        return text, None
    reason = _gets_away_with_check(before, played, best, list(pv_after_best or [])[:LINE_MOVES])
    if reason is None or reason["better"] in text:
        return text, None
    return text.replace(bare, f"{bare[:-1]} \u2014 {reason['better']}.", 1), reason["arrows"]


# "f5+ was better — it wins the queen on g4. It wins the queen."
_SAID_TWICE = re.compile(r"( wins the (\w+)\b.*?) It wins the \2\.")


def reword(caption: Optional[str], *, fen_before: str, played_san: str,
           best_san: Optional[str], pv_after_played: Sequence[str],
           pv_after_best: Sequence[str],
           last_capture: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """A caption that gives a weak reason said again, or None when nothing needs saying again."""
    token = _WHOLE_LINES.set(
        ((fen_before, played_san), list(pv_after_played or []), list(pv_after_best or [])))
    try:
        return _reword_whole(caption, fen_before=fen_before, played_san=played_san,
                             best_san=best_san, pv_after_played=pv_after_played,
                             pv_after_best=pv_after_best, last_capture=last_capture)
    finally:
        _WHOLE_LINES.reset(token)


def _reword_whole(caption: Optional[str], *, fen_before: str, played_san: str,
                  best_san: Optional[str], pv_after_played: Sequence[str],
                  pv_after_best: Sequence[str],
                  last_capture: Optional[str] = None) -> Optional[Dict[str, Any]]:
    facts = dict(fen_before=fen_before, played_san=played_san, best_san=best_san,
                 pv_after_played=pv_after_played, pv_after_best=pv_after_best,
                 last_capture=last_capture)
    started = _ONE_MORE_ATTACKER.sub("", _COUNTS_THE_MIDDLE.sub("", caption or ""))
    started = _SAID_TWICE.sub(r"\1", started)
    said = _reworded(started, **facts)
    text = said["caption"] if said else started
    try:
        final, arrows = _settle_check(text, **facts)
        final, pointed = _settle_weak_why(final, **facts)
        final, saved = _say_away_with_check(final, **facts)
    except ValueError:
        final, arrows, pointed, saved = text, None, None, None
    if final != text:
        kept = said["arrows"] if said and said["kind"] else None
        return {"kind": "check", "caption": final, "arrows": arrows or pointed or saved or kept}
    if said is None and started != (caption or ""):
        return {"kind": None, "caption": started, "arrows": None}
    return said


def _reworded(caption: Optional[str], *, fen_before: str, played_san: str,
              best_san: Optional[str], pv_after_played: Sequence[str],
              pv_after_best: Sequence[str],
              last_capture: Optional[str] = None) -> Optional[Dict[str, Any]]:
    facts = dict(fen_before=fen_before, played_san=played_san, best_san=best_san,
                 pv_after_played=list(pv_after_played or [])[:LINE_MOVES],
                 pv_after_best=list(pv_after_best or [])[:LINE_MOVES],
                 last_capture=last_capture)
    try:
        stripped, shown = _drop_what_is_beside_the_point(caption or "", **facts)
        settled, line_shown = _settle_open_line(stripped, **facts)
        settled = _settle_same_capture(settled, **facts)
        settled, won_back = _settle_sacrifice(settled, **facts)
        shown = line_shown or won_back or shown
        settled = _name_the_better_move(_settle_going_back(settled, **facts), **facts)
    except ValueError:
        return None
    filled, pointed = _fill_a_bare_card(settled, **facts)
    if filled != settled:
        return {"kind": "filled", "caption": filled, "arrows": pointed}
    said = _reword(settled, **facts)
    # Last: the sentences above are found by the words this one may change.
    final, arrows = _settle_what_follows(said["caption"] if said else settled, **facts)
    if final != (said["caption"] if said else settled):
        if arrows is not None:
            return {"kind": "what_follows", "caption": final, "arrows": arrows}
        return {**(said or {"kind": None, "arrows": None}), "caption": final}
    if said is None and settled != (caption or ""):
        best = _parse(chess.Board(fen_before), best_san)
        if shown:
            return {"kind": "open_line" if line_shown else "filled", "caption": settled,
                    "arrows": shown}
        return {"kind": None, "caption": settled, "arrows": [_arrow(best, "blue")] if best else []}
    return said


def _reword(caption: Optional[str], *, fen_before: str, played_san: str,
           best_san: Optional[str], pv_after_played: Sequence[str],
           pv_after_best: Sequence[str],
           last_capture: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """A weak caption said again with the real reason, or None when it is not weak."""
    text = caption or ""
    try:
        before = chess.Board(fen_before)
    except ValueError:
        return None
    played, best = _parse(before, played_san), _parse(before, best_san)
    text = _tidy(text, before, best)
    weak = next((rx for rx in _WEAK if rx.search(text)), None)
    if weak is None:
        weak = next((rx for rx in (_CENTER, _DEVELOP, _SLOW_PAWN) if rx.search(text)), None)
    if weak is None:
        weak = _ATTACKS if _misses_the_point(
            text, before, played_san, best_san, pv_after_played, pv_after_best) else None
    if weak is None and best is not None and _overpromises(text, before, best):
        weak = _TAKES
    if weak is None:
        return None if text == (caption or "") else {
            "kind": "tidied", "caption": text, "arrows": None}
    if weak is _TAKES:
        # What it takes is true; only the promise after it is not.
        bare = _TAKES.sub(lambda m: f"{m['lead']}{m['check'] or ''}.", text).strip()
        if ("that was attacking" not in text
                and before.piece_type_at(best.to_square) != chess.PAWN) and any(
                m.to_square == best.to_square for m in _after(before, best)[0].legal_moves):
            bare = weak.sub(".", text).strip()   # a trade, and no word on why it helps
    else:
        bare = weak.sub(".", text).strip()
    reason = (_answers_it(text, before, played, best, pv_after_played)
              if played and best else None) or proved_reason(
        fen_before, played_san, best_san, pv_after_played, pv_after_best, last_capture)
    if reason and not reason.get("better") and _PLAYED_SAID.search(text):
        # The caption already says what the move played lost.
        if weak is _TAKES:
            reason = (_better_takes(before, best, pv_after_best, last_capture)
                      or _better_trade(before, best, pv_after_best, last_capture))
        elif weak is not _ATTACKS and weak is not _WEAK[0]:
            reason = _better_reason(before, played, best, pv_after_played, pv_after_best,
                                    last_capture)
    if reason is None and weak in (_CENTER, _DEVELOP, _SLOW_PAWN) and best is not None:
        reason = _castles_next(before, best, pv_after_best)
    if reason is None and weak is _SLOW_PAWN:
        tip = weak.search(text)["tip"]
        return {"kind": None, "caption": f"{weak.sub('.', text).strip()} {tip}",
                "arrows": [_arrow(best, "blue")] if best else []}
    if reason is None and (weak is _DEVELOP or weak is _CENTER and best is not None
                           and before.fullmove_number <= 20
                           and before.piece_type_at(best.from_square) == chess.PAWN):
        return None if text == (caption or "") else {
            "kind": "tidied", "caption": text, "arrows": None}
    if reason is None:
        return {"kind": None, "caption": bare, "arrows": [_arrow(best, "blue")] if best else []}
    if reason.get("better"):
        said = weak.sub(f" — {reason['better']}.", text).strip()
    else:
        said = (f"{played_san} was the mistake here. {reason['played']} "
                f"{best_san} was better{_then(reason)}.")
        grade = re.match(re.escape(played_san) + r" (?:was|is) an? [^.—]*", text)
        if grade:
            said = (f"{grade.group(0).strip()}. {reason['played']} "
                    f"{best_san} was better{_then(reason)}.")
    return {"kind": reason["kind"], "caption": said, "arrows": reason["arrows"]}


# ── making the rest of the card follow ──────────────────────────────────

_WIN_BACK = "Can you find a way to win material back?"


def aligned_question(caption: Optional[str], question: Optional[Dict[str, Any]]
                     ) -> Optional[Dict[str, Any]]:
    """The coach's question, or None when it is about something else.

    A question that names no subject at all ("what was the threat?") is about
    nothing the caption could contradict, so it stays.
    """
    if not question:
        return question
    said = subjects(caption)
    # The opening sentence states the reason; the question only circles it.
    asked = subjects(question.get("narrative")) or subjects(question.get("question"))
    if asked and not (asked & said):
        return None
    if "material" not in said and _WIN_BACK in str(question.get("plan") or ""):
        # It assumes material was lost; the caption says no such thing.
        question = dict(question)
        question["plan"] = question["plan"].replace(_WIN_BACK, "").strip()
    return question


def _anchors(text: Optional[str], ignore: Set[str]) -> Set[str]:
    """The squares a sentence names, moves included, minus the two moves every part shares."""
    return set(re.findall(r"[a-h][1-8]", text or "")) - ignore


_MOTIFS = {
    "mate": r"\b(?:check)?mat(?:e|es|ing|ed)\b", "fork": r"\bfork|attacks two|both at once",
    "pin": r"\bpin(?:s|ned|ning)?\b", "skewer": r"\bskewer", "discovered": r"\bdiscover",
    "trapped": r"\btrap",
}


def _motifs(text: Optional[str]) -> Set[str]:
    return {m for m, rx in _MOTIFS.items() if re.search(rx, text or "", re.I)}


def same_reason(caption: Optional[str], other: Optional[str], *,
                played_san: str, best_san: Optional[str]) -> bool:
    """False when the two name different tactics, or squares they do not share."""
    one, two = _motifs(caption), _motifs(other)
    if ("mate" in one) != ("mate" in two) or (one and two and not one & two):
        return False
    shared = set(re.findall(r"[a-h][1-8]", f"{played_san} {best_san or ''}"))
    a, b = _anchors(caption, shared), _anchors(other, shared)
    return not (a and b) or bool(a & b)


def better_line(fen_before: str, best_san: Optional[str], pv_after_best: Sequence[str],
                plies: int = 4) -> List[str]:
    """The better move and the moves that follow it, each legal on the board.

    Stored lines start either with the better move or with the reply to it.
    """
    try:
        board = chess.Board(fen_before)
    except ValueError:
        return []
    first = _parse(board, best_san)
    if first is None:
        return []
    rest = _line(board, first, pv_after_best)
    line: List[str] = []
    for san in [best_san, *rest][:plies]:
        move = _parse(board, san)
        if move is None:
            break
        line.append(board.san(move))
        board.push(move)
    return line


def why_answer(text: str, *, arrows: Optional[List[Dict[str, Any]]], played_san: str,
               best_san: Optional[str], move_number: int, fen_before: str) -> Dict[str, Any]:
    """The card's own reason, in the shape the Why button reads."""
    return {
        "found": True, "engine": "card", "text": text,
        "better_move": best_san, "direction": "card",
        "arrows": arrows or [],
        "move_number": move_number, "played_san": played_san, "fen_before": fen_before,
    }
