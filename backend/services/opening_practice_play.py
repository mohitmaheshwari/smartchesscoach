"""Practise an opening on the Play With Coach board (T1 brief, section 7).

A student arrives with one position: the decision the opening coach picked
for them, or the end of their lesson's first moves. This module owns the
three things an ordinary coach game does not have there:

  * the link that brings them (`play_link`);
  * replies a real opponent would make, not only the book line
    (`realistic_reply`);
  * the few words beside the board that help them understand where they are
    (`card`), and the note of what they did, kept in the evidence store the
    opening coach already reads (opening_learning).

Nothing here decides chess. The stronger move is the opening coach's
(engine-checked) one; a different move is judged by the engine; every other
sentence is the lesson's own, at that exact position, or a board fact.
"""
from __future__ import annotations

import asyncio
import io
import logging
import random
import re
from collections import Counter
from typing import Any, Dict, List, Mapping, Optional
from urllib.parse import parse_qs, urlencode, urlparse

import chess
import chess.pgn

logger = logging.getLogger(__name__)

PAGE = "/play-with-coach"
# How long the coach answers like a person before the ordinary opponent takes
# over: by then the game has left the opening.
GUIDED_REPLIES = 8
# With one known reply, play it this often. The rest of the time the ordinary
# opponent answers, so the student cannot learn the practice by heart.
ONE_REPLY_SHARE = 0.65
OWN_GAMES_READ = 60
OWN_REPLIES_KEPT = 40
OWN_REPLY_PLIES = 12
NOTE_MAX = 160


def _pos(fen: str) -> str:
    return " ".join(str(fen or "").split()[:4])


def _board(fen: Optional[str]) -> Optional[chess.Board]:
    try:
        board = chess.Board(str(fen))
    except (ValueError, TypeError):
        return None
    return board if board.is_valid() and not board.is_game_over() else None


def _side(colour: Any) -> Optional[str]:
    colour = str(colour or "").lower()
    return colour if colour in ("white", "black") else None


def _to_move(board: chess.Board) -> str:
    return "white" if board.turn == chess.WHITE else "black"


def _lesson(lesson_key: Optional[str]) -> Dict[str, Any]:
    from services.opening_library_service import OPENING_DATABASE
    return OPENING_DATABASE.get(lesson_key or "") or {}


def _index(lesson_key: Optional[str]) -> Mapping[str, Any]:
    from services.opening_coach import lesson_index
    if not lesson_key:
        return {}
    return lesson_index(_lesson(lesson_key).get("canonical_key") or lesson_key)


# ── the link ────────────────────────────────────────────────────────────────

def play_link(fen: Optional[str], colour: Optional[str], href: Optional[str]) -> Dict[str, Any]:
    """What the opening coach puts under practice.play_with_coach.

    `href` is the lesson link the recommendation already carries; the lesson
    and the objective are read from it so the caller passes nothing new.
    """
    side = _side(colour)
    parsed = urlparse(href or "")
    parts = parsed.path.strip("/").split("/")
    lesson = parts[1] if len(parts) == 2 and parts[0] == "openings" else None
    if lesson and not _lesson(lesson):
        lesson = None
    board = _board(fen)
    if board is not None and side and _to_move(board) != side:
        # A lesson preview can stop after the student's own move. Step back so
        # the board opens with the student to move.
        board = _student_to_move(lesson, side)
    if board is None or not side:
        return {"available": False, "reason": "no position", "href": None}
    query = {"mode": "practice", "opening_fen": board.fen(), "color": side}
    if lesson:
        query["lesson"] = lesson
    objective = (parse_qs(parsed.query).get("objective") or [None])[0]
    if objective:
        query["objective"] = objective
    return {"available": True, "reason": None, "href": f"{PAGE}?{urlencode(query)}"}


def _student_to_move(lesson_key: Optional[str], side: str) -> Optional[chess.Board]:
    from services.opening_coach import _lesson_preview_line
    board = chess.Board()
    for san in _lesson_preview_line(lesson_key)[:-1]:
        board.push_san(san)
    return board if board.move_stack and _to_move(board) == side else None


# ── starting ────────────────────────────────────────────────────────────────

def session_fields(raw: Any, starting_fen: Optional[str], user_color: str) -> Optional[Dict[str, Any]]:
    """What the game keeps about its practice, or None when this is not one."""
    if not isinstance(raw, Mapping) or _board(starting_fen) is None:
        return None
    lesson = str(raw.get("lesson") or "") or None
    if lesson and not _lesson(lesson):
        lesson = None
    objective = str(raw.get("objective") or "")[:200] or None
    return {"fen": starting_fen, "user_color": user_color,
            "lesson_key": lesson, "objective_key": objective}


# ── the opponent ────────────────────────────────────────────────────────────

def replies_in_games(pgns: List[Optional[str]], fen: str, colour: str) -> List[Dict[str, Any]]:
    """What the student's real opponents played after this position, in games
    that reached it: [{"pos", "uci", "n"}]."""
    target = _pos(fen)
    student = chess.WHITE if colour == "white" else chess.BLACK
    seen: Counter = Counter()
    for pgn in pgns:
        if not pgn:
            continue
        try:
            game = chess.pgn.read_game(io.StringIO(pgn))
        except Exception:
            continue
        if game is None or game.headers.get("FEN"):
            continue
        board, left = game.board(), None
        for move in game.mainline_moves():
            if left is None and _pos(board.fen()) == target:
                left = OWN_REPLY_PLIES
            if left is not None:
                if left == 0:
                    break
                if board.turn != student:
                    seen[(_pos(board.fen()), move.uci())] += 1
                left -= 1
            elif board.ply() > 40:
                break
            board.push(move)
    return [{"pos": p, "uci": u, "n": n} for (p, u), n in seen.most_common(OWN_REPLIES_KEPT)]


def known_replies(practice: Mapping[str, Any], fen: str) -> Dict[str, int]:
    """{uci: weight} the opponent may really choose here: what this student's
    opponents played, and every answer the lesson covers."""
    board = _board(fen)
    if board is None:
        return {}
    here, out = _pos(fen), Counter()
    for row in practice.get("replies") or []:
        if row.get("pos") == here:
            out[str(row.get("uci"))] += max(1, int(row.get("n") or 1))
    for uci in _index(practice.get("lesson_key")).get(here) or {}:
        out[uci] += 1
    legal = {m.uci() for m in board.legal_moves}
    return {u: n for u, n in out.items() if u in legal}


def realistic_reply(practice: Optional[Mapping[str, Any]], fen: str, coach_replies: int,
                    rng: Optional[random.Random] = None) -> Optional[str]:
    """The opponent's next move as SAN, or None for the ordinary opponent.

    `coach_replies` is how many moves the opponent has made in this game. The
    ordinary opponent already plays like a person of the student's strength
    for anyone PWC_HUMAN_OPPONENT_USERS names; that switch stays the only
    thing that loads that model.
    """
    board = _board(fen)
    if not practice or board is None or coach_replies >= GUIDED_REPLIES:
        return None
    rng = rng or random.Random()
    known = known_replies(practice, fen)
    if known and (len(known) > 1 or rng.random() < ONE_REPLY_SHARE):
        uci = rng.choices(list(known), weights=list(known.values()), k=1)[0]
        return board.san(chess.Move.from_uci(uci))
    return None


# ── the words beside the board ──────────────────────────────────────────────

ASK_OWN = "This spot is from your own games. What is the stronger move?"  # allow-noncentral-caption: engine fact
ASK_OPENING = "Play on from here. I will not always choose the usual move."


def _ask(practice: Mapping[str, Any]) -> str:
    """The first words of a practice with no one decision behind it."""
    if chess.Board(practice["fen"]).fullmove_number > 1:
        return ASK_OPENING
    return f"Let’s play it. I’m {'Black' if practice['user_color'] == 'white' else 'White'}."


async def _prepare(db, user_id: str, practice: Dict[str, Any]) -> Dict[str, Any]:
    """Filled once, on the first look: the objective behind the position and
    the replies this student has really met."""
    from services.opening_coach import (
        objective_by_key, objective_idea, objective_snapshot, plain, teaching_point)
    out: Dict[str, Any] = {"ready": True, "replies": []}
    key = practice.get("objective_key")
    if key:
        try:
            obj = await objective_by_key(db, user_id, key)
        except Exception:
            logger.exception("opening practice: objective lookup failed")
            obj = None
        # Only when the board really opened on that decision.
        if obj and _pos(obj["fen"]) == _pos(practice["fen"]) and obj["player_color"] == practice["user_color"]:
            fam = obj.get("family") or {}
            out["objective"] = objective_snapshot(obj)
            # Only a hint that says something: taking one counts as help.
            point = teaching_point(obj["fen"], obj["played_san"], obj["better_san"]) or {}
            out["hint"] = plain(point.get("title"))
            out["idea"] = plain(objective_idea(obj, fam.get("lesson_key")))
    try:
        rows = await db.games.find(
            {"user_id": user_id, "user_color": practice["user_color"], "platform": {"$ne": "coach"}},
            {"_id": 0, "pgn": 1},
        ).sort("played_at_utc", -1).limit(OWN_GAMES_READ).to_list(OWN_GAMES_READ)
        out["replies"] = await asyncio.to_thread(
            replies_in_games, [r.get("pgn") for r in rows], practice["fen"], practice["user_color"])
    except Exception:
        logger.exception("opening practice: own games not read")
    return out


def _first_move(session: Mapping[str, Any], practice: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The student's move in the position they came to practise."""
    for item in session.get("move_history") or []:
        if item.get("by") == "coach":
            continue
        if item.get("uci") and _pos(item.get("fen_before")) == _pos(practice["fen"]):
            return item
        return None
    return None


def _was_stopped(session: Mapping[str, Any]) -> bool:
    """Did the coach hold back a first move here? Then what followed had help."""
    return any(d.get("layer") == "critical_interrupt" and int(d.get("move_index") or 0) == 0
               for d in session.get("coaching_decisions") or [])


def _why_better(fen: str, played_san: str, better_san: str,
                reply_line: Optional[List[str]]) -> tuple:
    """(what the stronger move does, what the student's own move lets the
    opponent do). Both are the opening coach's own checks of the board and the
    engine's reply; a part they do not prove is None."""
    from services.opening_coach import teaching_point, what_better_does, what_it_allows
    reply = (reply_line or [None])[0]
    good = bad = None
    does = what_better_does(fen, played_san, better_san) or ""
    # "Puts your knight on d4" only says the move over again.
    if does and not does.startswith("The better move puts your "):  # allow-noncentral-caption: board fact
        good = re.sub(r"(^|(?<=\. ))The better move ", "It ", does)  # allow-noncentral-caption: board fact
    allows = what_it_allows(fen, played_san, better_san, reply)
    if allows and allows.startswith("Then your opponent "):
        bad = f"After {played_san}, {allows[len('Then '):]}"  # allow-noncentral-caption: board fact
    elif allows and allows.startswith("Then the "):
        bad = f"After {played_san} comes {reply}, and {allows[len('Then '):]}"  # allow-noncentral-caption: board fact
    if not (good or bad):
        good = (teaching_point(fen, played_san, better_san) or {}).get("why")
    return good, bad


async def _grade(db, session: Mapping[str, Any], practice: Dict[str, Any],
                 move: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """Judge the first move once, and write down what the student did."""
    from services.opening_learning import (
        SOUND_CP, answer_was_just_shown, record_objective_evidence)
    from services.opening_practice_evidence import evaluate_practice_alternative

    grades = practice.get("grades") or []
    done = next((g for g in grades if g["uci"] == move["uci"]), None)
    if done:
        return done
    snap = practice["objective"]
    board, allows = _board(practice["fen"]), None
    try:
        played = chess.Move.from_uci(move["uci"])
        better = board.parse_san(snap["better_san"])
        san = board.san(played)
    except (ValueError, KeyError, AssertionError):
        return None
    if played == better:
        verdict = "found"
        idea = practice.get("idea")
        text = "That is the stronger move." + (f" {idea}" if idea else " Now play on.")  # allow-noncentral-caption: engine fact
    else:
        checked = await evaluate_practice_alternative(board, played)
        if checked is None:
            return None  # the engine did not answer: say nothing, ask again later
        if int(checked.get("cp_loss") or 0) <= SOUND_CP:
            verdict = "sound"
            text = "Good move. I had another one in mind, and yours is just as good."  # allow-noncentral-caption: engine fact
        else:
            verdict = "missed"
            why, allows = _why_better(practice["fen"], san, board.san(better), checked.get("reply_line"))
            text = f"The stronger move was {board.san(better)}." + (f" {why}" if why else "")  # allow-noncentral-caption: engine fact
    lesson = snap.get("lesson_key") or practice.get("lesson_key")
    helped = bool(grades or practice.get("hint_used") or _was_stopped(session))
    mastery_key = (_lesson(lesson).get("canonical_key") or lesson) if lesson else None
    if mastery_key and not helped:
        helped = await answer_was_just_shown(db, session["user_id"], mastery_key, snap["key"])
    grade = {"uci": move["uci"], "verdict": verdict, "text": text, "allows": allows, "helped": helped}
    # One writer: two requests can be looking at the same move.
    claimed = await db.coach_sessions.update_one(
        {"session_id": session["session_id"],
         "opening_practice.grades.uci": {"$ne": move["uci"]}},
        {"$push": {"opening_practice.grades": grade}})
    if claimed.modified_count and mastery_key:
        event = "missed" if verdict == "missed" else "assisted" if helped else "independent"
        await record_objective_evidence(db, session["user_id"], mastery_key, snap, event)
    return grade


def _clean(text: Optional[str]) -> Optional[str]:
    """Lesson words fit for the card: short, and no figures. A square's name
    is not a figure; the rest of this page speaks in squares too."""
    text = " ".join(x for x in re.split(r"(?<=[.!?])\s+", (text or "").strip())
                    if "our players" not in x)  # a count of other people's games
    bare = re.sub(r"\b[a-h][1-8]\b", "", text)
    return text if text and len(text) <= NOTE_MAX and not re.search(r"\d", bare) else None


def _coach_words(last: Mapping[str, Any], user_color: str,
                 history: List[Mapping[str, Any]]) -> Optional[str]:
    """What the coach's card would say of the coach's last move, when that is a
    capture or a threat to something of the student's."""
    if _board(last.get("fen_before")) is None:
        return None
    try:
        from services.live_v5_teaching import coach_move_narration_for_live_move
        said = coach_move_narration_for_live_move(
            fen_before=last["fen_before"], played_san=last["move"], user_color=user_color,
            move_history_san=[m["move"] for m in history if m.get("move")],
            full_move_number=chess.Board(last["fen_before"]).fullmove_number,
            better_reply=bool(last.get("better_reply")))
    except Exception:
        logger.exception("opening practice: the coach's move was not described")
        return None
    words = (said or {}).get("explanation") or ""
    return words if "x" in str(last["move"]) or "attacks your" in words else None


def _material(board: chess.Board, side: chess.Color) -> int:
    worth = ((chess.PAWN, 1), (chess.KNIGHT, 3), (chess.BISHOP, 3), (chess.ROOK, 5), (chess.QUEEN, 9))
    return sum(n * len(board.pieces(piece, side)) for piece, n in worth)


def _after_the_lesson(first: Mapping[str, Any], user_color: str) -> Optional[str]:
    """The coach moved first: the game carries on from the move the student
    just found. A recapture is the other half of the swap they chose, not
    something they lost. Silent when nothing follows from the lesson; what the
    coach's move attacks, the page says itself."""
    from services.coach_move_answer import coach_threat
    board = _board(first.get("fen_before"))
    if board is None or "x" not in str(first.get("move") or ""):
        return None
    move = board.parse_san(first["move"])
    if coach_threat(board, move):
        return None
    board.push(move)
    mine = chess.WHITE if user_color == "white" else chess.BLACK
    if _material(board, mine) != _material(board, not mine):
        return None
    castle = board.has_castling_rights(mine) and not board.is_check()
    return "Good, we’re level." + (" Now get your king safe." if castle else "")  # allow-noncentral-caption: board fact


def position_note(session: Mapping[str, Any], practice: Mapping[str, Any],
                  brief: bool = False) -> Optional[str]:
    """One short line about the opponent's last move, or None. `brief` when
    the coach is already saying something about the student's own move."""
    from services.opening_coach import _OTHER_VOICE
    history = session.get("move_history") or []
    last = next((m for m in reversed(history) if m.get("by") == "coach"), None)
    if last is None:
        return None
    if session.get("pwc2") and history[0] is last:
        return _after_the_lesson(last, practice["user_color"])
    before = _pos(last.get("fen_before"))
    index = _index(practice.get("lesson_key"))
    step = (index.get(before) or {}).get(last.get("uci"))
    lesson = _lesson(practice.get("lesson_key"))
    own_side = str(lesson.get("color") or "").lower() == practice["user_color"]
    # Something of the student's is gone: that comes before any lesson. The
    # words are the coach's usual ones for a capture (R17, caption_pipeline).
    said = _coach_words(last, practice["user_color"], history)
    if history[-1] is not last:
        said = None  # the student has already answered it
    if "x" in str(last.get("move") or ""):
        return said
    parts = []
    if not session.get("pwc2") and not brief and any(r.get("pos") == before and r.get("uci") == last.get("uci")
                         for r in practice.get("replies") or []):
        parts.append("You have met this reply in your own games.")
    # The lesson speaks from its own side of the board, so its words about
    # the opponent are only right for a student on that side.
    if step and own_side:
        words = _clean(step.get("explanation"))
        if words and words.split()[0] in ("They", "White", "Black"):
            parts.append(words)
    if not brief and index and not step and _pos(last.get("fen_after")) not in index:
        out_at = next((m for m in history
                       if m.get("by") == "coach" and _pos(m.get("fen_after")) not in index), None)
        if out_at is last:
            idea = next((k for k in (_clean(x) for x in lesson.get("key_ideas") or [])
                         if k and own_side and not _OTHER_VOICE.search(k)), None)
            parts.append("We are past the lesson now."
                         + (f" {said}" if said else f" Keep this in mind: {idea}" if idea else " Trust what you learned."))
    return " ".join(parts) or said


def _first_words(session: Mapping[str, Any], practice: Mapping[str, Any],
                 own: bool) -> Optional[str]:
    if session.get("move_history"):
        return None
    if not session.get("pwc2"):
        return ASK_OWN if own else ASK_OPENING
    if _to_move(chess.Board(practice["fen"])) != practice["user_color"]:
        return None
    return ASK_OWN if own else _ask(practice)


async def card(db, session: Mapping[str, Any], want_hint: bool = False) -> Optional[Dict[str, Any]]:
    """What the coach says beside the board now. None when not a practice."""
    stored = session.get("opening_practice")
    if not isinstance(stored, Mapping) or not stored.get("fen"):
        return None
    practice: Dict[str, Any] = dict(stored)
    sid = {"session_id": session["session_id"]}
    if not practice.get("ready"):
        found = await _prepare(db, session["user_id"], practice)
        practice.update(found)
        await db.coach_sessions.update_one(
            sid, {"$set": {f"opening_practice.{k}": v for k, v in found.items()}})
    move = _first_move(session, practice)
    if want_hint and practice.get("hint") and not move:
        practice["hint_used"] = True
        await db.coach_sessions.update_one(sid, {"$set": {"opening_practice.hint_used": True}})
    lesson = _lesson(practice.get("lesson_key"))
    from services.opening_coach import plain
    own = practice.get("objective")
    grade = await _grade(db, session, practice, move) if own and move else None
    own_moves = sum(1 for m in session.get("move_history") or [] if m.get("by") != "coach")
    note = position_note(session, practice, brief=bool(grade and own_moves == 1))
    told = None
    if grade and own_moves == 1:
        told = grade["text"]
        # A capture on the board already shows what the move allowed.
        if grade.get("allows") and not note:
            told = f"{told} {grade['allows']}"
    return {
        "title": plain(lesson.get("name")) or "Your opening",
        "ask": _first_words(session, practice, bool(own)),
        "can_hint": bool(own and practice.get("hint") and not move and not practice.get("hint_used")),
        "hint": practice.get("hint") if practice.get("hint_used") and not move else None,
        # It is about the first move, so it goes when the second one is made.
        "verdict": {"kind": grade["verdict"], "text": told} if told else None,
        "note": note,
    }
