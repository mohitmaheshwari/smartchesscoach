"""What the coach says before opening a game: two or three sentences.

The first screen of the phone review told one game four times over five
screens. A coach sitting down with a student says what decided the game, what
to look at, and opens the board. That is this: how the game went, the move
that decided it, and the one thing to check next time.

Built from the ledger (services.game_ledger) and the stored engine lines, by
rules. A piece is only called lost when the line takes it and nothing takes
back, and a mate only when the engine stored one. Where nothing can be proved
the move is still named, and no reason is given for it.
"""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import chess

WINNING = 300
EDGE = 150
DECIDED = 200          # already this far behind (or ahead), a move decides nothing
EARLY = 12

_VALUE = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9}
_NAME = {chess.KNIGHT: "knight", chess.BISHOP: "bishop", chess.ROOK: "rook", chess.QUEEN: "queen"}
_A = {"queen": "your queen", "rook": "a rook", "bishop": "a bishop", "knight": "a knight"}

_NEXT_TIME = {
    "piece": "Before you move, check what they can take.",
    "mate": "Before you move, look at every check they have.",
    "queen": "Before you move, check that your queen has a safe square.",
    "rook": "Before you move, check that your rook has a safe square.",
    "missed_mate": "When you attack, look at every check first.",
}
_DONE = "That is what I wanted you to see."
_COUNT = ("", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten")
_LOOK = "Play through it and see which move you would change."


def piece_taken_for_good(board: chess.Board, san: str, then: Optional[str] = None,
                         already: int = 0) -> Optional[str]:
    """The piece `san` takes when the taker comes out at least two ahead.

    `already` is what the side losing the piece had just taken. `then` is the
    engine's answer, when known; without it any recapture counts as made.
    """
    try:
        move = board.parse_san(san)
    except ValueError:
        return None
    lost = board.piece_type_at(move.to_square)
    if lost not in _NAME:
        return None
    after = board.copy(stack=False)
    after.push(move)
    back = 0
    if then:
        try:
            answer = after.parse_san(then)
            if answer.to_square == move.to_square:
                back = _VALUE.get(after.piece_type_at(move.to_square), 0)
        except ValueError:
            return None
    elif any(m.to_square == move.to_square for m in after.legal_moves):
        back = _VALUE.get(after.piece_type_at(move.to_square), 0)
    return _NAME[lost] if _VALUE[lost] - already - back >= 2 else None


def _lost_by(e: Mapping[str, Any], row: Mapping[str, Any]) -> Optional[str]:
    """The piece the player's own move lost in the engine's line."""
    line = [str(s) for s in row.get("pv_after_played") or []]
    if not line:
        return None
    try:
        board = chess.Board(e["fen_before"])
        move = board.parse_san(e["san"])
    except (ValueError, KeyError):
        return None
    won = _VALUE.get(board.piece_type_at(move.to_square), 0)
    board.push(move)
    return piece_taken_for_good(board, line[0], line[1] if len(line) > 1 else None, won)


def _my_mistake(e: Mapping[str, Any], row: Mapping[str, Any]) -> Tuple[str, str]:
    """(what it was, the sentence) for a mistake or a missed mate of the player's."""
    san = e["san"]
    ev = e.get("evidence") or {}
    if e.get("kind") == "missed_mate":
        best = ev.get("best")
        if not best:
            return "missed_mate", f"You had a forced mate, and you played {san}."
        what = "checkmate" if str(best).endswith("#") else "the start of a forced mate"
        return "missed_mate", f"{best} was {what}, and you played {san}."
    danger = e.get("danger") or {}
    kind, reply, theirs = danger.get("kind"), danger.get("reply"), ev.get("their_reply")
    let_off = e.get("punished") is False
    found = bool(reply) and reply == theirs
    if kind == "mate_allowed":
        if let_off:
            return "mate", f"{san} let them force checkmate, and they missed it."
        if str(reply or "").endswith("#"):
            return "mate", f"{san} let them play {reply}, checkmate."
        return "mate", f"{san} let them force checkmate."
    lost = _lost_by(e, row)
    if lost:
        if found:
            return "piece", f"{san} lost {_A[lost]}."
        return "piece", f"{san} left your {lost} there to be taken, and they missed it."
    if kind in ("queen_trapped", "rook_trapped"):
        piece = kind.split("_")[0]
        return piece, (f"{san} let {reply} trap your {piece}." if found
                       else f"After {san}, {reply} would have trapped your {piece}.")
    if kind == "queen_lost":
        return "queen", (f"{san} let them win your queen with {reply}." if found
                         else f"After {san} they could have won your queen with {reply}.")
    best = ev.get("best")
    if best and best != san:
        return "move", f"The move to look at is {san}. {best} was better."
    return "move", f"The move to look at is {san}."


def _their_mistake(e: Mapping[str, Any], answer_row: Mapping[str, Any], player_is_white: bool) -> str:
    san, answer = e["san"], e.get("your_answer")
    ev = e.get("evidence") or {}
    info = answer_row.get("mate_info") if isinstance(answer_row.get("mate_info"), dict) else {}
    mate = info.get("before")
    if str(answer or "").endswith("#"):
        return f"{san} let you play {answer}, checkmate."
    if isinstance(mate, int) and mate and (mate > 0) == player_is_white:
        if e.get("taken"):
            return f"{san} let you force checkmate, and you found it with {answer}."
        return f"{san} let you force checkmate."
    try:
        board = chess.Board(e["fen_before"])
        missed = _best_taking(board, ev.get("their_best"), board.parse_san(san))
        if missed:
            return f"They could have taken your {missed[0]} with {missed[1]}, and they played {san}."
        theirs = _VALUE.get(board.piece_type_at(board.parse_san(san).to_square), 0)
        board.push_san(san)
        if e.get("taken") and answer:
            won = piece_taken_for_good(board, str(answer), already=theirs)
            if won:
                return f"{san} left their {won} loose, and you took it with {answer}."
    except (ValueError, KeyError):
        pass
    if e.get("taken") and answer:
        return f"They went wrong with {san}, and you found {answer}."
    return f"They went wrong with {san}."


def _best_taking(board: chess.Board, best: Optional[str], played: chess.Move):
    """(piece, move) they could simply have taken. The engine's move when it
    was stored; else a queen or rook standing there with nothing to take back."""
    if best:
        piece = piece_taken_for_good(board, str(best))
        return (piece, best) if piece else None
    if board.is_capture(played):
        return None
    worth = {name: _VALUE[kind] for kind, name in _NAME.items()}
    found = []
    for move in board.legal_moves:
        if not board.is_capture(move) or move.promotion:
            continue
        san = board.san(move)
        piece = piece_taken_for_good(board, san)
        if piece in ("queen", "rook"):
            found.append((piece, san))
    return max(found, key=lambda f: worth[f[0]], default=None)


def _swing(e: Mapping[str, Any]) -> int:
    return abs((e.get("eval_after") or 0) - (e.get("eval_before") or 0))


def _biggest(events, test) -> Optional[Mapping[str, Any]]:
    return max((e for e in events if test(e)), key=_swing, default=None)


def _how_it_went(ledger: Mapping[str, Any], main: Optional[Mapping[str, Any]]) -> str:
    curve = list(ledger.get("curve") or [0])
    hi, lo, final = max(curve), min(curve), curve[-1]
    outcome = ledger.get("outcome")
    if outcome == "win":
        if lo <= -WINNING:
            return "You were losing this game, and you came back to win it."
        if main is not None and main.get("kind") == "missed_mate":
            return "You won this game, and you could have won it sooner."
        if lo > -EDGE:
            return "You won this game, and you were never in trouble."
        return "You won this game, but it was close."
    if outcome == "draw":
        if hi >= WINNING:
            return "You were winning this game, and it ended in a draw."
        if lo <= -WINNING:
            return "You were losing this game, and you saved a draw."
        return "This game ended in a draw."
    if outcome != "loss":
        return "Here is how this game went."
    if (ledger.get("finish") or {}).get("termination") == "timeout" and final > -EDGE:
        return ("You were winning when your time ran out." if final >= EDGE
                else "Your time ran out, and the game was still close.")
    if hi >= WINNING:
        return "You were winning this game, and it got away."
    if hi >= EDGE:
        return "You had the better position, and it got away."
    if main is not None and (main.get("move_number") or 99) <= EARLY:
        return "This game went wrong early."
    if main is not None and (main.get("eval_before") or 0) > -EDGE:
        return "This game was close for a long time."
    return "This was a hard game."


def opening_words(
    ledger: Mapping[str, Any],
    move_evaluations: Sequence[Mapping[str, Any]],
    user_color: str,
) -> List[str]:
    """Two or three sentences, in the order a coach would say them."""
    return opening(ledger, move_evaluations, user_color)["words"]


def opening(
    ledger: Mapping[str, Any],
    move_evaluations: Sequence[Mapping[str, Any]],
    user_color: str,
) -> Dict[str, Any]:
    """The sentences, the moves they name in order, and the one to end on.

    The phone walks the student through exactly the moves the coach has just
    named, so both come from here and cannot name different ones.
    """
    player_is_white = str(user_color or "white").lower() == "white"
    side = "w" if player_is_white else "b"
    rows: Dict[Tuple[Any, Any], Mapping[str, Any]] = {
        (r.get("move_number"), r.get("move")): r for r in move_evaluations or []
        if (str(r.get("fen_before") or "").split(" ") + ["", ""])[1] == side
    }
    events = list(ledger.get("events") or [])
    mine = [e for e in events if e.get("kind") in ("your_mistake", "missed_mate")]
    gifts = [e for e in events if e.get("kind") == "their_mistake"]
    row_of = lambda e: rows.get((e.get("move_number"), e.get("san"))) or {}  # noqa: E731

    outcome = ledger.get("outcome")
    curve = list(ledger.get("curve") or [0])
    main = None
    if outcome == "win":
        if min(curve) > -EDGE:
            main = next((e for e in mine if (e.get("evidence") or {}).get("quicker")), None)
        main = main or _biggest(gifts, lambda e: (e.get("eval_before") or 0) < DECIDED)
    elif outcome == "draw" and max(curve) < WINNING and min(curve) <= -WINNING:
        main = _biggest(gifts, lambda e: (e.get("eval_before") or 0) < -EDGE)
    else:
        main = _biggest(mine, lambda e: (e.get("eval_before") or 0) > -DECIDED)

    clock = (ledger.get("finish") or {}).get("termination") == "timeout"
    if outcome in ("win", "loss") and not events and not clock and max(map(abs, curve)) < EDGE:
        # Won or lost, and nothing stored says how.
        return {"words": [], "moments": [], "closing": None}

    words = [_how_it_went(ledger, main)]
    kind = None
    named: List[Tuple[Mapping[str, Any], str]] = []
    if main is not None and main.get("kind") == "their_mistake":
        number = main.get("move_number")
        answer = next((r for (n, san), r in rows.items() if san == main.get("your_answer")
                       and n in (number, (number or 0) + 1)), {})
        words.append(_their_mistake(main, answer, player_is_white))
        named = [(main, words[-1])]
    elif main is not None:
        kind, text = _my_mistake(main, row_of(main))
        named = [(main, text)]
        if kind == "piece":
            text, named = _and_again(main, text, mine, row_of)
        words.append(text)

    lesson = _NEXT_TIME.get(kind or "")
    # The move that decided it was theirs: the habit to take away is the one the
    # player's own mistakes share, and only when two or more share it.
    if lesson is None and kind is None:
        lesson = _most_common_lesson(mine, row_of)
    if lesson:
        words.append(lesson)
    elif len(words) < 2:
        words.append(_LOOK)
    moments = []
    for i, (e, says) in enumerate(named):
        moments.append({
            "move_number": e.get("move_number"), "san": e.get("san"),
            "side": "you" if e in mine else "them",
            "got_there": _got_there(e, named[i - 1][0] if i else None),
            "says": says,
        })
    return {"words": words, "moments": moments, "closing": lesson or _DONE}


def _got_there(e: Mapping[str, Any], earlier: Optional[Mapping[str, Any]]) -> str:
    """One line on how the game stood when the student came to this move."""
    number, stood = e.get("move_number"), e.get("eval_before")
    if stood is None:
        return f"This is move {number}."
    level = abs(stood) < EDGE
    state = ("the game was level" if level else
             "you were winning" if stood >= WINNING else
             "you had the better position" if stood > 0 else
             "you were losing" if stood <= -WINNING else "they had the better position")
    gap = (number or 0) - (earlier.get("move_number") or 0) if earlier else 0
    if 0 < gap < len(_COUNT):
        return f"{_COUNT[gap]} {'move' if gap == 1 else 'moves'} later, {state}."
    return f"{'At' if level else 'By'} move {number} {state}."


def _and_again(main, text: str, mine, row_of) -> Tuple[str, List[Tuple[Mapping[str, Any], str]]]:
    """Two or three pieces lost the same way are one sentence, in order, and
    each is a move to look at."""
    which = []
    lost = []
    for e in mine:
        if e.get("kind") != "your_mistake":
            continue
        kind, said = _my_mistake(e, row_of(e))
        if kind == "piece" and said.startswith(f"{e['san']} lost "):
            lost.append(said.rstrip("."))
            which.append(e)
    if len(lost) < 2 or main not in which:
        return text, [(main, text)]
    at = which.index(main)
    cut = max(0, min(at, len(lost) - 3))
    lost, which = lost[cut:][:3], which[cut:][:3]
    for i, said in enumerate(lost):
        piece = said.split(" lost ")[1]
        if any(earlier.endswith(f" lost {piece}") for earlier in lost[:i]):
            lost[i] = said.replace(" lost a ", " lost another ")
    named = [(e, f"{said}.") for e, said in zip(which, lost)]
    if len(lost) == 2:
        return f"{lost[0]}, and then {lost[1]}.", named
    return f"{lost[0]}, then {lost[1]}, then {lost[2]}.", named


def _most_common_lesson(mine, row_of) -> Optional[str]:
    counts: Dict[str, int] = {}
    for e in mine:
        kind, _ = _my_mistake(e, row_of(e))
        if kind in _NEXT_TIME:
            counts[kind] = counts.get(kind, 0) + 1
    top = max(counts, key=counts.get, default=None)
    return _NEXT_TIME[top] if top and counts[top] >= 2 else None
