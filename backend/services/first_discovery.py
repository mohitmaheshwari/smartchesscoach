"""The first thing the coach has to say about a new student's own game.

docs/meet_your_coach_scope.md, Scenes 6 and 7. One moment, chosen so that
everything said about it is a fact on the board:

  mated   the game ended in checkmate one move after theirs
  taken   the opponent really did take something, and it really did win it
  missed  there was a move whose gain services.position_reasons can prove

Nothing here reads a caption, a score, or a language model. A game with no
such moment gets none: measured 2026-12-09 on the latest lost game of 72
production accounts, 42 had one. The other 30 are told so, not given a
weaker one.

One game is not a habit. Nothing here may say that a student does something
often, and the objective it suggests is always called a first guess.
"""
from __future__ import annotations

import hashlib
import io
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence

import chess
import chess.pgn

from services.coach_plan_service import VALUE, intents
from services.legal_exchange_verifier import captured_value_cp, independent_exchange_gain
from services.position_reasons import MIN_GAIN_CP, explain_best_move

logger = logging.getLogger(__name__)

SURFACE = "first_lesson"
MIN_LOSS_CP = 100        # the product's own line for a move that cost something
BOARD_IDEAS = 3          # more buttons than this is a form

# What each kind of moment is the first guess at. Names and words for these
# live in services.coaching_objective and services.session_goal_service.
TOPIC_OF = {"taken": "piece_safety", "missed": "missed_tactic", "mated": "king_safety"}

QUESTION = {
    "reply": "Now sit on the other side of the board. What can they play?",
    "move": "Back to before your move. There was something here for you. Can you find it?",
}

# Praise is for a move that took something to find. "Kept a piece safe" and
# "answered a threat" happen several times in every game, and said to a
# stranger about an ordinary move they sound like flattery.
PRAISED = ("found_best_in_critical", "punished_opponent_blunder")


def _name(board: chess.Board, square: int) -> str:
    return chess.piece_name(board.piece_type_at(square))


def _side(color: chess.Color) -> str:
    return "white" if color == chess.WHITE else "black"


# ---------------------------------------------------------------- the moment

def _wins_something(board: chess.Board, reply: chess.Move, already_won: int = 0) -> bool:
    """This capture leaves the taker ahead, after paying for what it lost first."""
    if not board.is_capture(reply):
        return False
    return independent_exchange_gain(board, reply.to_square, reply) - already_won >= MIN_GAIN_CP


def _mates(board: chess.Board, move: chess.Move) -> bool:
    after = board.copy(stack=False)
    after.push(move)
    return after.is_checkmate()


def _moment(before: chess.Board, move: chess.Move, reply: Optional[chess.Move],
            best: Optional[chess.Move]) -> Optional[Dict[str, Any]]:
    after = before.copy(stack=False)
    after.push(move)
    won = captured_value_cp(before, move)
    if reply is not None and _mates(after, reply):
        return {"kind": "mated"}
    if best is not None and best != move and best in before.legal_moves:
        nxt = before.copy(stack=False)
        nxt.push(best)
        if nxt.is_checkmate() and explain_best_move(before, best):
            return {"kind": "missed", "best": best}
    if reply is not None and _wins_something(after, reply, won):
        return {"kind": "taken"}
    if best is not None and best != move and best in before.legal_moves \
            and _beats(before, best, won) and explain_best_move(before, best):
        return {"kind": "missed", "best": best}
    return None


def _beats(before: chess.Board, best: chess.Move, won: int) -> bool:
    """Is this worth telling someone whose own move took something too?

    "There was something here for you" is wrong to say to a student who took
    that same knight with another piece. Seen in the first real run."""
    return won < MIN_GAIN_CP or captured_value_cp(before, best) > won


def _best_by_position(evaluations: Sequence[Mapping[str, Any]]) -> Dict[str, str]:
    return {_key(m["fen_before"]): str(m.get("best_move") or "")
            for m in evaluations or ()
            if not m.get("is_opponent_move") and m.get("fen_before")}


def _key(fen: str) -> str:
    """The position, whatever each writer does with the en-passant square and
    the move counters."""
    return " ".join(str(fen).split(" ")[:3])


def _parse(board: chess.Board, text: str) -> Optional[chess.Move]:
    for read in (board.parse_san, board.parse_uci):
        try:
            return read(text)
        except ValueError:
            continue
    return None


def find_moment(game: Mapping[str, Any], observations: Sequence[Mapping[str, Any]],
                evaluations: Sequence[Mapping[str, Any]],
                at_ply: Optional[int] = None) -> Optional[Dict[str, Any]]:
    """The moment worth showing: the first one that changed the game, or else
    the first one at all. Board only; safe to run on a request in a thread.

    `at_ply` asks for the moment at one ply instead of the best one, for a
    moment the student has already been told about."""
    from services.game_story import _decisive

    try:
        played = chess.pgn.read_game(io.StringIO(str(game.get("pgn") or "")))
    except Exception:                                      # noqa: BLE001
        played = None
    if played is None:
        return None
    me = chess.BLACK if str(game.get("user_color") or "").lower() == "black" else chess.WHITE
    cost = {_key(o["fen_before"]): o for o in observations or () if o.get("fen_before")}
    best_at = _best_by_position(evaluations)
    moves = list(played.mainline_moves())
    board = played.board()
    candidates: List[Dict[str, Any]] = []
    for i, move in enumerate(moves):
        if board.turn == me:
            seen = cost.get(_key(board.fen()))
            if seen and int(seen.get("cp_loss") or 0) >= MIN_LOSS_CP:
                candidates.append({"ply": i, "before": board.copy(stack=False), "move": move,
                                   "reply": moves[i + 1] if i + 1 < len(moves) else None,
                                   "best": best_at.get(_key(board.fen())) or "",
                                   "decisive": _decisive(seen)})
        board.push(move)

    if at_ply is not None:
        candidates = [c for c in candidates if c["ply"] == at_ply]
    for c in sorted(candidates, key=lambda x: (not x["decisive"], x["ply"])):
        found = _moment(c["before"], c["move"], c["reply"], _parse(c["before"], c["best"]))
        if found:
            return {**c, **found}
    return None


# ------------------------------------------------------------ what they meant

def ideas(before: chess.Board, move: chess.Move) -> List[Dict[str, str]]:
    """What this move could have been for, read off the board: a label to tap,
    and what the coach says back. Never a guess at what they were thinking."""
    facts = intents(before, move)
    after = before.copy(stack=False)
    after.push(move)
    piece = _name(before, move.from_square)
    here, there = chess.square_name(move.from_square), chess.square_name(move.to_square)
    out: List[Dict[str, str]] = []

    if before.is_castling(move):
        out.append({"id": "castle", "label": "Get my king safe",
                    "reply": "Right, that’s what castling is for."})
    if before.is_capture(move) and not before.is_en_passant(move):
        victim = _name(before, move.to_square)
        out.append({"id": "capture", "label": f"Take the {victim}",
                    "reply": f"Right, it takes the {victim} on {there}."})
    if after.is_check():
        out.append({"id": "check", "label": "Give check", "reply": "Right, it gives check."})
    if before.is_check():
        out.append({"id": "escape", "label": "Get out of check", "reply": "Right, you were in check."})
    elif facts["escape"] and piece != "pawn":
        out.append({"id": "escape", "label": f"Move my {piece} out of danger",
                    "reply": f"Right, your {piece} on {here} was under attack."})
    worth = {chess.piece_name(t): v for t, v in VALUE.items()}
    for f in sorted((f for f in facts["intents"] if f["kind"] == "defend"),
                    key=lambda f: -worth[f["piece"]]):
        out.append({"id": f"defend:{f['sq']}", "label": f"Protect my {f['piece']} on {f['sq']}",
                    "reply": f"Right, your {f['piece']} on {f['sq']} was under attack."})
    for f in sorted((f for f in facts["intents"] if f["kind"] == "attack" and f["piece"] != "pawn"),
                    key=lambda f: -worth[f["piece"]]):
        out.append({"id": f"attack:{f['sq']}", "label": f"Attack the {f['piece']} on {f['sq']}",
                    "reply": f"Right, from {there} it attacks the {f['piece']}."})
    if facts["develops"] and piece != "king":
        out.append({"id": "develop", "label": f"Bring my {piece} into the game",
                    "reply": f"Right, your {piece} was still on its starting square."})
    out = out[:BOARD_IDEAS]
    out.append({"id": "other", "label": "Something else" if out else "I had an idea of my own",
                "reply": "Fair enough."})
    out.append({"id": "unsure", "label": "I wasn’t sure what to play",
                "reply": "Good to know. Let’s look at it together."})
    out.append({"id": "forgot", "label": "I don’t remember",
                "reply": "That’s fine. Let’s look at it again."})
    return out


# ----------------------------------------------------------------- the answer

def _task(m: Mapping[str, Any]) -> str:
    return "move" if m["kind"] == "missed" else "reply"


def _board(m: Mapping[str, Any]) -> chess.Board:
    """The position the student answers in."""
    board = m["before"].copy(stack=False)
    if _task(m) == "reply":
        board.push(m["move"])
    return board


def _answer(m: Mapping[str, Any]) -> chess.Move:
    return m["best"] if m["kind"] == "missed" else m["reply"]


def _why(m: Mapping[str, Any], move: chess.Move) -> Optional[str]:
    """Why this answer is right, or None when the board does not prove it is."""
    board = _board(m)
    if m["kind"] == "missed":
        return explain_best_move(board, move)
    piece, there = _name(board, move.from_square), chess.square_name(move.to_square)
    if _mates(board, move):
        return f"Their {piece} goes to {there}, and it’s checkmate."
    if m["kind"] == "taken" and _wins_something(board, move, captured_value_cp(m["before"], m["move"])):
        took = f"Their {piece} takes your {_name(board, move.to_square)} on {there}"
        after = board.copy(stack=False)
        after.push(move)
        if any(r.to_square == move.to_square for r in after.legal_moves):
            return f"{took}. Even if you take back, they come out ahead."
        return f"{took}, and you can’t take it back."
    return None


def grade(m: Mapping[str, Any], answer: str) -> Dict[str, Any]:
    """Judge one answer. "" means they asked to be shown."""
    board = _board(m)
    target = _answer(m)
    tried = _parse(board, answer) if answer else None
    why = _why(m, tried) if tried is not None else None
    shown = tried if why else target
    said = why or _why(m, target) or ""
    if m["kind"] != "missed":
        if shown == m["reply"]:
            said += " That’s what they played in the game."
        else:
            said += f" In the game they played {board.san(m['reply'])}."
    return {"verdict": "correct" if why else ("incorrect" if answer else "skipped"),
            "explanation": said.strip(), "answer_move": shown.uci()}


# ------------------------------------------------------------- what is sent

def event_id(game_id: str, m: Mapping[str, Any]) -> str:
    return "fd_" + hashlib.sha256(f"{game_id}:{m['ply']}".encode()).hexdigest()[:16]


def public_moment(game_id: str, m: Mapping[str, Any]) -> Dict[str, Any]:
    """The page's copy. The answer is not in it."""
    before, move = m["before"], m["move"]
    board, task = _board(m), _task(m)
    after = before.copy(stack=False)
    after.push(move)
    return {
        "item_id": event_id(game_id, m),
        "moment": task,
        "you_are": _side(before.turn),
        "move_number": before.fullmove_number,
        "san": before.san(move),
        "played": {"fen": after.fen(), "uci": move.uci()},
        "ideas": ideas(before, move),
        "prompt": QUESTION[task],
        "fen": board.fen(),
        "side_to_move": _side(board.turn),
        "context_move": move.uci() if task == "reply" else "",
    }


def first_guess(m: Optional[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    """What to work on first, when the coach has only this game to go on."""
    if not m:
        return None
    from services.coaching_objective import objective_title
    from services.session_goal_service import _FOCUS_GOALS

    topic = TOPIC_OF[m["kind"]]
    return {"topic_key": topic, "title": objective_title(topic),
            "what_to_do": _FOCUS_GOALS[topic], "first_guess": True}


# ------------------------------------------------------------------ the stores

# The page says "I've read your first game" as soon as the worker marks the game
# read (analysis_worker sets is_analyzed), but the move rows this reads are
# written a few seconds after that: 2.5 to 10 s on all ten local test connects
# of 2026-12-18. A student who tapped straight away was told "I've read your
# whole game" with nothing to look at -- right after the waiting page had said
# it had found the moment. So for a game read just now, wait for its rows.
JUST_READ_SECONDS = 90   # a game read longer ago than this never waits
ROWS_WAIT_SECONDS = 30   # longest one request waits for them
ROWS_POLL_SECONDS = 0.5


def _utc(when: Any) -> Optional[datetime]:
    if not isinstance(when, datetime):
        return None
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


async def _rows_written(db: Any, game: Mapping[str, Any], *, now=None, sleep=None) -> None:
    """Return once this game's move rows exist, or when waiting stops making sense."""
    import asyncio

    sleep = sleep or asyncio.sleep
    clock = now or (lambda: datetime.now(timezone.utc))
    key = {"game_id": game["game_id"], "user_id": game["user_id"]}
    state = await db.games.find_one(key, {"_id": 0, "is_analyzed": 1, "analyzed_at": 1}) or {}
    read_at = _utc(state.get("analyzed_at"))
    if not state.get("is_analyzed") or read_at is None:
        return
    if (clock() - read_at).total_seconds() > JUST_READ_SECONDS:
        return
    for _ in range(int(ROWS_WAIT_SECONDS / ROWS_POLL_SECONDS)):
        if await db.move_observations.find_one(key, {"_id": 1}):
            return
        await sleep(ROWS_POLL_SECONDS)
    else:
        if not await db.move_observations.find_one(key, {"_id": 1}):
            logger.warning("[first-discovery] %s: no move rows %ss after it was read",
                           game["game_id"], ROWS_WAIT_SECONDS)


async def load_moment(db: Any, game: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    import asyncio

    await _rows_written(db, game)
    analysis = await db.game_analyses.find_one(
        {"game_id": game["game_id"]},
        {"_id": 0, "stockfish_analysis.move_evaluations.fen_before": 1,
         "stockfish_analysis.move_evaluations.best_move": 1,
         "stockfish_analysis.move_evaluations.is_opponent_move": 1}) or {}
    observations = await db.move_observations.find(
        {"game_id": game["game_id"], "user_id": game["user_id"]},
        {"_id": 0, "fen_before": 1, "cp_loss": 1, "eval_before": 1,
         "eval_after": 1, "color": 1}).to_list(length=400)
    evaluations = (analysis.get("stockfish_analysis") or {}).get("move_evaluations") or []
    found = await asyncio.to_thread(find_moment, game, observations, evaluations)
    # A moment may already have been proved before the full read and shown to
    # the student while the rest was being read (services/first_moment.py).
    # Once a board is on the screen about one move, asking about a different
    # one is the coach changing the subject. So when the full read ranks another
    # candidate above it, keep the one they were shown -- proved by the same
    # function at the same depth. If the full read cannot prove it, the
    # review's own pick stands.
    told = game.get("first_moment_ply")
    if told is not None and found is not None and int(told) != int(found["ply"]):
        kept = await asyncio.to_thread(
            find_moment, game, observations, evaluations, int(told))
        if kept is not None:
            return kept
    return found


async def praise_for(db: Any, game: Mapping[str, Any]) -> Optional[str]:
    """One good move from this game, in the words Home and the coach already
    use for it, or None. Verified against the board before it is returned."""
    from services.objective_practice import (
        STRENGTH_CANDIDATES, STRENGTH_KINDS, STRENGTH_PROJECTION,
        checked_strength_note)

    for kind, selector in STRENGTH_KINDS:
        if kind not in PRAISED:
            continue
        rows = await db.move_observations.find(
            {"game_id": game["game_id"], "user_id": game["user_id"],
             "fen_before": {"$type": "string"}, **selector},
            STRENGTH_PROJECTION).to_list(length=STRENGTH_CANDIDATES)
        for row in rows:
            note = await checked_strength_note(db, kind, row)
            if note.get("verified"):
                return note["text"]
    return None


async def objective_for(db: Any, user_id: str, m: Optional[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    """The coach's own objective when there is one; otherwise a first guess."""
    from services.area_practice_links import practice_link
    from services.coaching_objective import active_objective

    current = await active_objective(db, user_id)
    if current and current.get("title") and current.get("what_to_do"):
        out = {k: current[k] for k in ("topic_key", "title", "what_to_do")}
        out["first_guess"] = False
    else:
        out = first_guess(m)
    if out:
        try:
            out["practice"] = await practice_link(db, user_id, out["topic_key"])
        except Exception as exc:                           # noqa: BLE001
            logger.debug("no practice link for %s: %s", user_id, exc)
            out["practice"] = None
    return out


async def remember(db: Any, *, user_id: str, game_id: str, m: Mapping[str, Any],
                   idea: Mapping[str, str], graded: Mapping[str, Any]) -> None:
    """Keep what they said, where every coach already looks for it.

    The row has no `act`, so it does not use up the one conversation Game
    Review may open about this game.
    """
    from services.coaching_conversation_runtime import REFLECTION_KIND, _evidence_class

    before = m["before"]
    san = before.san(m["move"])
    now = datetime.now(timezone.utc)
    rid = f"{event_id(game_id, m)}_{user_id}"
    told = {"unsure": "I wasn't sure what to play.", "forgot": "I don't remember why I played it.",
            "other": "I had another idea."}.get(
                idea["id"], f"My idea: {idea['label'][0].lower()}{idea['label'][1:]}.")
    document = {
        "reflection_id": rid, "schema_version": "first_discovery.v1",
        "reflection_kind": REFLECTION_KIND, "surface": SURFACE,
        "user_id": user_id, "game_id": game_id, "updated_at": now,
        "evidence_class": await _evidence_class(db, user_id),
        "coaching": {
            "move_number": before.fullmove_number,
            "about": f"move {before.fullmove_number} {san} in the first game we looked at",
            "position_fen": before.fen(),
            "input_mode": "options",
            "student_option": told,
            "found_when_asked": graded["verdict"] == "correct",
        },
    }
    await db.reflection_sessions.update_one(
        {"reflection_id": rid},
        {"$set": document, "$setOnInsert": {"created_at": now}}, upsert=True)
