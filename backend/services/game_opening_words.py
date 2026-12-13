"""What the coach says before opening a game: two or three sentences.

The first screen of the phone review told one game four times over five
screens. A coach sitting down with a student says what decided the game, what
to look at, and opens the board. That is this: how the game went, the move
that decided it, and the one thing to check next time.

Built from the ledger (services.game_ledger) and the stored engine lines, by
rules. A piece is only called lost when the stored best play leaves them that
piece down (services.line_balance), and a mate only when the engine stored one.
Where the better move is named, the reason comes from the same prover the
review cards use (services.card_reason.real_reason, on the stored lines), so
the opening and the card for that move give one reason. Where nothing can be
proved the move is still named, and the student is asked what the better move
does instead of being handed a bare "X was better."
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import chess

from services.game_story_plan import choose_events, event_text
from services.line_balance import CANNOT_TELL, LOST, lost_or_not, piece_lost, taken_for_nothing

WINNING = 300
EDGE = 150
DECIDED = 200          # already this far behind (or ahead), a move decides nothing
EARLY = 12

_A = {"queen": "your queen", "rook": "a rook", "bishop": "a bishop", "knight": "a knight"}

_NEXT_TIME = {
    "piece": "Before you move, check what they can take.",
    "mate": "Before you move, look at every check they have.",
    "queen": "Before you move, check that your queen has a safe square.",
    "rook": "Before you move, check that your rook has a safe square.",
    "check": "Before you move, look at every check they have.",
    "missed_mate": "When you attack, look at every check first.",
    "their_mistake": "When they go wrong, look at every check and capture you have.",
}
# What each lesson is about, in the names the student's focus goes by, so that
# a page with both can tell whether they are one piece of advice or two.
_ABOUT = {"piece": "piece_safety", "queen": "piece_safety", "rook": "piece_safety",
          "mate": "king_safety", "check": "king_safety", "missed_mate": "missed_tactic",
          "their_mistake": "missed_tactic"}
# Where nothing above was earned, the habit every coach starts with.
_HABIT = "In your next game, look at every check and every capture before you move."
_COUNT = ("", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten")
_MORE = 4
_PLAY_ON = "When you are winning, play on."
_LOOK = "Play through it and see which move you would change."


def _lost_by(e: Mapping[str, Any], row: Mapping[str, Any]) -> Optional[str]:
    """The piece the player's own move lost in the engine's line."""
    if not e.get("fen_before"):
        return None
    return piece_lost(e["fen_before"], _line(e, row))


def _line(e: Mapping[str, Any], row: Mapping[str, Any]) -> List[str]:
    return [str(e.get("san")), *[str(s) for s in row.get("pv_after_played") or []]]


def _lost_to_a_check(e: Mapping[str, Any], row: Mapping[str, Any]) -> Optional[Tuple[str, str]]:
    """(piece, check) when the engine's line checks and then takes a piece for
    good: a fork, told by what it costs."""
    line = _line(e, row)
    if len(line) < 4:
        return None
    try:
        board = chess.Board(e["fen_before"])
        board.push_san(line[0])
        check = board.parse_san(line[1])
        if board.is_capture(check) or not board.gives_check(check):
            return None
        board.push(check)
        board.push_san(line[2])
        if board.parse_san(line[3]).from_square != check.to_square:
            return None
    except (ValueError, KeyError):
        return None
    piece = piece_lost(e["fen_before"], line, taken_at=3)
    return (piece, line[1]) if piece else None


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
    forked = _lost_to_a_check(e, row)
    if forked:
        piece, check = forked
        return "check", (f"{san} let them win your {piece} with {check}." if check == theirs
                         else f"After {san} they could have won your {piece} with {check}.")
    if kind in ("queen_trapped", "rook_trapped"):
        piece = kind.split("_")[0]
        return piece, (f"{san} let {reply} trap your {piece}." if found
                       else f"After {san}, {reply} would have trapped your {piece}.")
    if kind == "queen_lost":
        return "queen", (f"{san} let them win your queen with {reply}." if found
                         else f"After {san} they could have won your queen with {reply}.")
    best = ev.get("best")
    said = f"{san} {_what_it_did(e)}." if _what_it_did(e) else f"The move to look at is {san}."
    if not best or best == san:
        return "move", said
    return "move", f"{said} {_better_sentence(e, row, best)}"


# A reason that says or implies a piece changes hands: it must hold over the
# whole stored line, not just its first capture (services.line_balance).
_MENTION = re.compile(r"\b(pawn|knight|bishop|rook|queen)s?(?: on ([a-h][1-8]))?\b")
# A verb that moves a piece from one side to the other, and what follows it.
_VERB = re.compile(r"\b(?:takes?|taken|taking|wins?|won|winning|loses?|lost|trap(?:s|ped)?|forks?|forking)"
                   r"\b ?(?:(?:your|the|their|a|an|both) )?")
# Said after the piece it is about: "...your knight, and it has nowhere safe to go".
_AFTER_IT = re.compile(r"nowhere safe|at once|at the same time|can only save|save both")
_TYPES = {"knight": chess.KNIGHT, "bishop": chess.BISHOP, "rook": chess.ROOK, "queen": chess.QUEEN}
_OK = "ok"


def _taken(text: str) -> List[Tuple[int, Optional[int]]]:
    """(piece type, square or None) of each piece the text says may change
    hands (both, for a fork); empty when what it says is taken is a pawn, a
    move, or nothing."""
    found = []
    for verb in _VERB.finditer(text):
        rest = text[verb.end():]
        if re.match(r"it\b", rest):
            before = list(_MENTION.finditer(text[:verb.start()]))
            if before:
                found.append(before[-1])
            continue
        after = _MENTION.match(rest)
        if after:
            found.append(after)
    for cue in _AFTER_IT.finditer(text):
        # What is hit, not what hits it: from the last "attacks" before the cue.
        head = text[:cue.start()]
        hits = list(re.finditer(r"\battacks\b", head))
        segment = head[hits[-1].end():] if hits else head
        found.extend(m for m in _MENTION.finditer(segment) if m.group(1) != "pawn")
    return [(_TYPES[m.group(1)], chess.parse_square(m.group(2)) if m.group(2) else None)
            for m in found if m.group(1) != "pawn"]


def _holds(fen: str, san: str, best: str, row: Mapping[str, Any], reason: Mapping[str, Any]) -> str:
    """_OK, or line_balance's NOT_LOST / CANNOT_TELL for the piece the reason
    says is taken. The capture is found in the stored line: ours after the
    better move, theirs after the move played."""
    text = " ".join(str(reason.get(k) or "") for k in ("played", "better", "then"))
    claims = _taken(text)
    if not claims:
        return _OK
    theirs = bool(reason.get("played"))
    line = ([san, *(row.get("pv_after_played") or [])] if theirs
            else [best, *(row.get("pv_after_best") or [])])
    return _verdict(fen, line, claims, ours_first=not theirs)


def _verdict(fen: str, line: Sequence[str], claims, ours_first: bool) -> str:
    """_OK when the stored line leaves the claimed piece lost, else line_balance's
    word for it. ours_first: the first move of `line` is the side that takes."""
    theirs = not ours_first
    try:
        board = chess.Board(fen)
        for i, move_san in enumerate(line):
            move = board.parse_san(str(move_san))
            ours_to_move = i % 2 == 1 if theirs else i % 2 == 0
            taken = board.piece_at(move.to_square)
            if ours_to_move and taken is not None and any(
                    taken.piece_type == kind and (square is None or move.to_square == square)
                    for kind, square in claims):
                verdict = lost_or_not(fen, line, i)[0]
                return _OK if verdict == LOST else verdict
            board.push(move)
    except ValueError:
        pass
    return CANNOT_TELL


def _card_reason(e: Mapping[str, Any], row: Mapping[str, Any], best: str) -> Optional[Dict[str, Any]]:
    """The first reason the review card's prover finds that also holds over
    the whole stored line. A piece "taken" that the line gives back is passed
    over for the next reason; one the line cannot settle ends the search, and
    the student is asked instead."""
    if not e.get("fen_before"):
        return None
    from services.card_reason import reasons

    row = row if row.get("move") == e.get("san") else {}
    fen, san = str(e["fen_before"]), str(e["san"])
    try:
        for reason in reasons(fen, san, best, list(row.get("pv_after_played") or []),
                              list(row.get("pv_after_best") or [])):
            verdict = _holds(fen, san, best, row, reason)
            if verdict == _OK:
                return reason
            if verdict == CANNOT_TELL:
                return None
    except (ValueError, KeyError, AttributeError):
        return None
    return None


def _better_sentence(e: Mapping[str, Any], row: Mapping[str, Any], best: str,
                     than: bool = False) -> str:
    """"X was better" with the one reason the stored line proves, or, where it
    proves none, a question about the position for the student to answer."""
    from services.card_reason import _then

    san = str(e.get("san"))
    better = f"{best} was better than {san}" if than else f"{best} was better"
    reason = _card_reason(e, row, best)
    if reason and reason.get("better"):
        return f"{better} — {reason['better']}."
    if reason and reason.get("played"):
        return f"{reason['played']} {better}{_then(reason)}."
    return f"{better}. What does it do that {san} does not?"


def _what_it_did(e: Mapping[str, Any]) -> Optional[str]:
    """What the move did to the game, where no reason for it can be proved."""
    before, after = e.get("eval_before"), e.get("eval_after")
    if before is None or after is None:
        return None
    if before > -EDGE and after <= -EDGE:
        return "turned the game their way"
    if before >= WINNING and after < EDGE:
        return "gave away most of your advantage"
    return None


def _their_mistake(e: Mapping[str, Any], answer_row: Mapping[str, Any], player_is_white: bool,
                   row_before: Optional[Mapping[str, Any]] = None,
                   game_after: Sequence[str] = ()) -> str:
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
    missed = _could_have_taken(e, row_before or {})
    if missed:
        return f"They could have taken your {missed[0]} with {missed[1]}, and they played {san}."
    if e.get("taken") and answer:
        won = _left_loose(e, str(answer), answer_row)
        if won:
            return f"{san} left their {won} loose, and you took it with {answer}."
        # No line is stored after a move the engine itself would have played:
        # what the game then did is the line.
        why = _answer_reason(answer_row, str(answer), "pv_after_played", game_after)
        return f"They went wrong with {san}, and you found {answer}." + (f" {why}" if why else "")
    best = ev.get("your_best")
    if best and answer and best != answer and answer_row.get("best_move") == best:
        why = _answer_reason(answer_row, str(best), "pv_after_best")
        if why:
            return f"They went wrong with {san}, and {best} would have punished it. {why}"
        # The student's own answer is a stored move like any other: the card
        # prover's reason for the better one, held over the line.
        reason = _card_reason({"fen_before": answer_row.get("fen_before"), "san": answer},
                              answer_row, str(best))
        if reason and reason.get("better"):
            return (f"They went wrong with {san}, and {best} would have punished it "
                    f"\u2014 {reason['better']}.")
        return f"They went wrong with {san}. What could you have played instead of {answer}?"
    return f"They went wrong with {san}."


def _answer_reason(row: Mapping[str, Any], move_san: str, line_key: str,
                   game_after: Sequence[str] = ()) -> Optional[str]:
    """What the student's answer (or the answer they missed) does, proved on
    the board against every reply (position_reasons.explain_best_move), and,
    where it says a piece is taken, held over the stored line (line_balance)."""
    from services.position_reasons import explain_best_move

    fen = str(row.get("fen_before") or "")
    try:
        board = chess.Board(fen)
        move = board.parse_san(move_san)
        said = explain_best_move(board, move)
    except (ValueError, KeyError, AttributeError):
        return None
    if not said:
        return None
    claims = _taken(said)
    after = list(row.get(line_key) or []) or list(game_after)
    if claims and _verdict(fen, [move_san, *after], claims, ours_first=True) != _OK:
        return None
    return said


def _game_after(move_evaluations: Sequence[Mapping[str, Any]], row: Mapping[str, Any],
                plies: int = 12) -> List[str]:
    """The moves the game went on with after `row`'s move. The stored rows may
    hold one side only; the move between two of them is the one legal move
    that leads from the first position to the next."""
    rows = [m for m in move_evaluations or [] if m.get("fen_before") and m.get("move")]
    start = next((i for i, m in enumerate(rows) if m is row), None)
    if start is None:
        return []
    out: List[str] = []
    try:
        board = chess.Board(str(row["fen_before"]))
        board.push_san(str(row["move"]))
        for nxt in rows[start + 1:]:
            target = str(nxt["fen_before"]).split(" ")[0]
            if board.board_fen() != target:
                step = _leads_to(board, target)
                if step is None:
                    break
                out.append(board.san(step))
                board.push(step)
            out.append(board.san(board.parse_san(str(nxt["move"]))))
            board.push_san(str(nxt["move"]))
            if len(out) >= plies:
                break
    except (ValueError, KeyError):
        pass
    return out[:plies]


def _leads_to(board: chess.Board, target: str) -> Optional[chess.Move]:
    """The legal move from `board` that leaves the pieces as in `target`."""
    for move in board.legal_moves:
        board.push(move)
        reached = board.board_fen() == target
        board.pop()
        if reached:
            return move
    return None


def _left_loose(e: Mapping[str, Any], answer: str, row: Mapping[str, Any]) -> Optional[str]:
    """The piece the opponent's move really left for the answer to take."""
    if not e.get("fen_before"):
        return None
    line = [str(s) for s in row.get("pv_after_played") or []]
    if line:
        return piece_lost(e["fen_before"], [e["san"], answer, *line])
    # No line is stored after a move the engine itself would have played.
    best = str(row.get("best_move") or "")
    return taken_for_nothing(e["fen_before"], [e["san"], answer]) if best == answer else None


def _could_have_taken(e: Mapping[str, Any], row: Mapping[str, Any]) -> Optional[Tuple[str, str]]:
    """(piece, move) the player's last move really left to be taken, when the
    opponent played something else. `row` is the player's stored move before."""
    line = [str(s) for s in row.get("pv_after_played") or []]
    if not line or line[0].rstrip("+#") == str(e.get("san")).rstrip("+#"):
        return None
    piece = piece_lost(str(row.get("fen_before") or ""), [str(row.get("move")), *line])
    return (piece, line[0]) if piece else None


def _swing(e: Mapping[str, Any]) -> int:
    return abs((e.get("eval_after") or 0) - (e.get("eval_before") or 0))


def _biggest(events, test) -> Optional[Mapping[str, Any]]:
    return max((e for e in events if test(e)), key=_swing, default=None)


def _drawn_while_winning(ledger: Mapping[str, Any]) -> bool:
    # How it was drawn is not said: an imported "agreement" can be a repetition.
    return (ledger.get("outcome") == "draw"
            and (ledger.get("finish") or {}).get("termination") != "stalemate"
            and list(ledger.get("curve") or [0])[-1] >= WINNING)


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
        if _drawn_while_winning(ledger):
            return "You were winning when this game ended in a draw."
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
    elif _drawn_while_winning(ledger):
        main = next((e for e in reversed(mine) if e.get("kind") == "missed_mate"), None)
        main = main or _biggest(mine, lambda e: (e.get("eval_before") or 0) > -DECIDED)
    elif outcome == "draw" and max(curve) < WINNING and min(curve) <= -WINNING:
        main = _biggest(gifts, lambda e: (e.get("eval_before") or 0) < -EDGE)
    else:
        main = _biggest(mine, lambda e: (e.get("eval_before") or 0) > -DECIDED)

    clock = (ledger.get("finish") or {}).get("termination") == "timeout"
    if outcome in ("win", "loss") and not events and not clock and max(map(abs, curve)) < EDGE:
        # Won or lost, and nothing stored says how.
        return {"words": [], "moments": [], "closing": None, "about": None, "more": []}

    words = [_how_it_went(ledger, main)]
    kind = None
    named: List[Tuple[Mapping[str, Any], str]] = []
    if main is not None and main.get("kind") == "their_mistake":
        number = main.get("move_number")
        answer = next((r for (n, san), r in rows.items() if san == main.get("your_answer")
                       and n in (number, (number or 0) + 1)), {})
        text = _their_mistake(main, answer, player_is_white, _row_before(main, rows),
                              _game_after(move_evaluations, answer))
        named = [(main, text)]
        own = _how_they_got_there(events, mine, main, row_of) if min(curve) <= -WINNING else None
        if own:
            trouble, kind, said = own
            if kind == "mate" and "missed" not in said:
                said = f"{said.rstrip('.')}, and they missed it."   # the game was won
            named.insert(0, (trouble, said))
            # "They missed it" and "they could have taken it" are one thing.
            same = text.startswith("They could have") and events.index(main) - events.index(trouble) == 1
            if same:
                named.pop()
            text = said if same else f"{said} Then {'t' if text.startswith('They') else text[0]}{text[1:]}"
        words.append(text)
    elif main is not None:
        kind, text = _my_mistake(main, row_of(main))
        named = [(main, text)]
        if kind == "piece":
            text, named = _and_again(main, text, mine, row_of)
        elif kind == "move":
            text, named = _after_the_advantage(main, text, mine, row_of)
        words.append(text)
        found = _found(gifts, events, main, rows) if outcome == "win" and kind == "missed_mate" else None
        if found:
            words[0] = f"You won this game, and you found {found['san']} when they went wrong."
            words[1] = f"You could have won it sooner: {text}"
            named.insert(0, (found, ""))
            mine = [*mine, found]

    drawn = _drawn_while_winning(ledger)
    lesson = _PLAY_ON if drawn else _NEXT_TIME.get(kind or "")
    # The move that decided it was theirs: the habit to take away is the one the
    # player's own mistakes share, and only when two or more share it.
    if lesson is None and kind is None:
        kind = _most_common_kind(mine, row_of)
        lesson = _NEXT_TIME.get(kind or "")
    if lesson is None and main is not None and main.get("kind") == "their_mistake":
        kind = "their_mistake"
        lesson = _NEXT_TIME[kind]
    if lesson:
        words.append(lesson)
    elif len(words) < 2:
        words.append(_LOOK)
    moments = []
    for i, (e, _) in enumerate(named):
        moments.append({
            "move_number": e.get("move_number"), "san": e.get("san"),
            "side": "you" if e in mine else "them",
            "got_there": _got_there(e, named[i - 1][0] if i else None),
        })
    return {"words": words, "moments": moments, "closing": lesson or (_HABIT if moments else None),
            "about": None if drawn or not lesson else _ABOUT[kind],
            "more": _what_else(ledger, rows, row_of, named, player_is_white)}


def _what_else(ledger, rows, row_of, named, player_is_white) -> List[Dict[str, Any]]:
    """What else happened, for a student who asks: nothing already said, no
    move without something said about it, and no one thing said twice."""
    said = {(e.get("move_number"), e.get("san")) for e, _ in named}
    kinds = {_my_mistake(e, row_of(e))[0] for e, _ in named if e.get("kind") in ("your_mistake", "missed_mate")}
    lines = []
    for e in choose_events(ledger):
        answer = next(((n, san) for (n, san) in rows if san == e.get("your_answer")
                       and n in (e.get("move_number"), (e.get("move_number") or 0) + 1)), None)
        if (e.get("move_number"), e.get("san")) in said or answer in said:
            continue
        text = None
        if e.get("kind") in ("your_mistake", "missed_mate"):
            kind, text = _my_mistake(e, row_of(e))
            best = (e.get("evidence") or {}).get("best")
            if kind == "move":
                text = (_better_sentence(e, row_of(e), best, than=True)
                        if best and best != e["san"] else None)
            elif kind in ("mate", "missed_mate"):
                # The same thing five times over is one thing.
                text = None if kind in kinds else text
            kinds.add(kind)
        elif e.get("kind") == "their_mistake":
            text = _their_mistake(e, rows.get(answer) or {}, player_is_white, _row_before(e, rows))
            if text == f"They went wrong with {e['san']}.":
                best = (e.get("evidence") or {}).get("your_best")
                text = f"They went wrong with {e['san']}, and {best} was the answer." if best else None
        elif e.get("kind") == "you_boxed_in":
            text = event_text(e, {})
        if text:
            lines.append({"move_number": e.get("move_number"), "san": e.get("san"),
                          "side": e.get("side"), "text": text})
    return lines[:_MORE]


def _row_before(e: Mapping[str, Any], rows) -> Optional[Mapping[str, Any]]:
    """The player's stored move that led to the position of `e`."""
    at = str(e.get("fen_before") or "").split(" ")[0]
    for (number, san), row in rows.items():
        if number not in (e.get("move_number"), (e.get("move_number") or 0) - 1):
            continue
        try:
            board = chess.Board(row["fen_before"])
            board.push_san(str(san))
        except (ValueError, KeyError):
            continue
        if board.board_fen() == at:
            return row
    return None


def _after_the_advantage(main, text: str, mine, row_of) -> Tuple[str, List[Tuple[Mapping[str, Any], str]]]:
    """A won game often goes in two steps: the move that gave the advantage
    away, and the move that turned it. Both are moves to look at."""
    if _what_it_did(main) != "turned the game their way":
        return text, [(main, text)]
    first = None
    for e in mine[:mine.index(main)]:
        if e.get("kind") == "your_mistake" and _what_it_did(e) == "gave away most of your advantage" \
                and _my_mistake(e, row_of(e))[0] == "move":
            first = e
    if first is None:
        return text, [(main, text)]
    said = f"{first['san']} {_what_it_did(first)}."
    return f"{said[:-1]}, then {text}", [(first, said), (main, text)]


def _how_they_got_there(events, mine, gift, row_of):
    """(event, kind, sentence): the worst mistake of the player's before the
    gift that saved them, where the stored line shows what it cost."""
    best = None
    for e in mine:
        if e.get("kind") != "your_mistake" or events.index(e) > events.index(gift):
            continue
        kind, said = _my_mistake(e, row_of(e))
        if kind in _NEXT_TIME and (best is None or _swing(e) > _swing(best[0])):
            best = (e, kind, said)
    return best


def _found(gifts, events, before, rows) -> Optional[Dict[str, Any]]:
    """The player's good answer to the biggest gift they took, as a move to look at."""
    number = before.get("move_number") or 0
    good = {e.get("san") for e in events if e.get("kind") == "your_good_move"}
    gift = _biggest(gifts, lambda e: e.get("taken") and e.get("your_answer") in good
                    and e["your_answer"] == (e.get("evidence") or {}).get("your_best")
                    and (e.get("move_number") or 0) < number and (e.get("eval_before") or 0) < WINNING)
    if gift is None:
        return None
    at = next((n for (n, san) in rows if san == gift["your_answer"]
               and n in (gift["move_number"], gift["move_number"] + 1) and n < number), None)
    if at is None:
        return None
    return {"move_number": at, "san": gift["your_answer"], "side": "you", "eval_before": gift.get("eval_after")}


def _state(stood: int) -> str:
    if abs(stood) < EDGE:
        return "the game was level"
    if stood > 0:
        return "you were winning" if stood >= WINNING else "you had the better position"
    return "you were losing" if stood <= -WINNING else "they had the better position"


def _got_there(e: Mapping[str, Any], earlier: Optional[Mapping[str, Any]]) -> str:
    """One line on how the game stood when the student came to this move."""
    number, stood = e.get("move_number"), e.get("eval_before")
    if stood is None:
        return f"This is move {number}."
    level = abs(stood) < EDGE
    state = _state(stood)
    gap = (number or 0) - (earlier.get("move_number") or 0) if earlier else 0
    if 0 < gap < len(_COUNT):
        later = f"{_COUNT[gap]} {'move' if gap == 1 else 'moves'} later"
        same = earlier.get("eval_before") is not None and _state(earlier["eval_before"]) == state
        return f"{later}." if same else f"{later}, {state}."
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


def _most_common_kind(mine, row_of) -> Optional[str]:
    counts: Dict[str, int] = {}
    for e in mine:
        kind, _ = _my_mistake(e, row_of(e))
        if kind in _NEXT_TIME:
            counts[kind] = counts.get(kind, 0) + 1
    top = max(counts, key=counts.get, default=None)
    return top if top and counts[top] >= 2 else None
