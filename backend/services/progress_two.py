"""Progress 2: the coach's story of one student, behind the page-2 gate.

Only /progress-2 reads this. Today's /progress and the endpoint it calls
(GET /api/player/progress/student -> services/progress_student.build) are not
changed and not wrapped: this module CALLS that reader and writes words around
what it already returns. If this file were deleted, /progress would not notice.

What the story may say, and nothing else:

  * the opinion comes from his own games. Why he loses is
    services/student_evidence (five lost games at least, three of them turning
    on the same proven thing, or it says nothing); what we are working on and
    what he does well is services/progress_student, which Home and Learn read
    too, so the three cannot name different objectives.
  * every board is a position out of his own game with the move he played in
    it. Both are stored (`move_observations.fen_before`, `move_uci`); the SAN
    is read off that board with python-chess. No move, line or threat is
    written by hand here.
  * then it asks, and stops. The page never says WHY a move happened -- nobody
    has told us yet. That is the question.

When his games do not yet give one true moment, `story()` returns None and the
page shows a clearly marked example instead (frontend/src/progress2/sample.js).
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence

import chess

logger = logging.getLogger(__name__)

SCHEMA_VERSION = "progress_two.v1"
SURFACE = "progress_2"

# Games read for the boards. Bounded on purpose: no page load may scan
# game_analyses, and this one does not touch it at all.
MOMENT_GAMES = 12
MOST_MOMENTS = 3
TYPED_MOST = 2000

# Why his lost games went wrong, in the second person. The topic itself comes
# from the detector (services.student_evidence._topic_of); only the English is
# here, because that module's own sentences are written about "he".
WHY_HE_LOSES = {
    "piece_safety": "a piece was sitting where it could be taken",
    "king_safety": "your king was under attack and the attack was not answered",
    "missed_tactic": "there was something to win and it went past you",
    "time_management": "your clock ran out while the position was still fine",
}

_GAME = {"_id": 0, "game_id": 1, "result": 1, "user_color": 1, "platform": 1,
         "played_at_utc": 1, "opening": 1}
_MOVE = {"_id": 0, "game_id": 1, "ply": 1, "move_number": 1, "color": 1,
         "fen_before": 1, "move_uci": 1, "move_san": 1, "cp_loss": 1,
         "missed_pattern": 1, "subtype": 1, "severity": 1,
         # The two stored facts a note may quote, both of them the same ones
         # services/progress_student.py counts for this page's numbers.
         "missed_free_piece": 1, "ignored_opponent_threat": 1}

_WORST_FIRST = {"critical": 0, "moderate": 1, "minor": 2}


# --------------------------------------------------------------------------
# small helpers
# --------------------------------------------------------------------------
def _when(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _day(when: Optional[datetime]) -> Optional[str]:
    return f"{when.day} {when:%B}" if when else None


def _said(board: chess.Board, move: chess.Move) -> Optional[str]:
    try:
        return board.san(move)
    except (ValueError, AssertionError):
        return None


# --------------------------------------------------------------------------
# one moment: a position out of his game, and the move he played in it
# --------------------------------------------------------------------------
def _left_loose(board: chess.Board, played: chess.Move) -> Optional[str]:
    """"knight on e5": the piece he just moved, standing where it can be taken
    for nothing. None when the board does not show that."""
    from services.first_steps import is_hanging

    nxt = board.copy(stack=False)
    nxt.push(played)
    if not is_hanging(nxt, played.to_square):
        return None
    piece = nxt.piece_at(played.to_square)
    if piece is None or piece.piece_type == chess.PAWN:
        return None
    return f"{chess.piece_name(piece.piece_type)} on {chess.square_name(played.to_square)}"


def moment(row: Mapping[str, Any], after: Optional[Mapping[str, Any]],
           game: Mapping[str, Any], mid: str) -> Optional[Dict[str, Any]]:
    """None when the board cannot be read. A moment we cannot stand behind is
    left out rather than drawn."""
    from services.student_evidence import _topic_of, taken_piece

    fen, uci = row.get("fen_before"), row.get("move_uci")
    if not fen or not uci:
        return None
    try:
        board = chess.Board(fen)
        played = chess.Move.from_uci(str(uci))
    except (ValueError, TypeError):
        return None
    if played not in board.legal_moves:
        return None
    san = _said(board, played)
    if not san:
        return None

    # Every note below is either read off this board or quotes one stored
    # field by name. Nothing is inferred from the `missed_pattern` label
    # alone: it says something went wrong on this move, not what.
    took = taken_piece(row, after)            # his opponent really took it
    loose = _left_loose(board, played)        # checked on the position after
    if took:
        note = f"Your {took} could be taken, and it was."
    elif loose:
        note = f"Your {loose} could be taken here."
    elif row.get("missed_free_piece"):
        note = "There was a piece here you could have taken for nothing."
    elif row.get("ignored_opponent_threat"):
        note = "They had just threatened something, and this move let it happen."
    else:
        # A detector flagged the move, which is why this moment is here. What
        # exactly went wrong is not something this line may claim.
        note = "This is a move I would like you to look at again."

    when = _day(_when(game.get("played_at_utc")))
    number = row.get("move_number")
    href = f"/game/{game['game_id']}" + (f"?move={number}" if number else "")
    return {
        "id": mid,
        "fen": fen,
        "orientation": "black" if (row.get("color") or game.get("user_color")) == "black" else "white",
        "played": {"uci": str(uci), "san": san},
        "note": note,
        "topic": _topic_of(row),
        "when": when,
        "words": f"your game on {when}" if when else "one of your games",
        "href": href,
    }


def moments_from(games: Sequence[Mapping[str, Any]],
                 rows: Sequence[Mapping[str, Any]],
                 most: int = MOST_MOMENTS) -> List[Dict[str, Any]]:
    """At most one moment per game, worst first inside a game, newest game
    first. Pure, so the wording can be tested without a database."""
    by_game: Dict[str, List[Mapping[str, Any]]] = {}
    for row in rows:
        by_game.setdefault(str(row.get("game_id")), []).append(row)
    for moves in by_game.values():
        moves.sort(key=lambda r: r.get("ply") or r.get("move_number") or 0)

    out: List[Dict[str, Any]] = []
    for game in games:
        if len(out) >= most:
            break
        moves = by_game.get(str(game.get("game_id"))) or []
        wrong = sorted(
            (m for m in moves if m.get("missed_pattern")),
            key=lambda r: (_WORST_FIRST.get(str(r.get("severity")), 3), -(r.get("cp_loss") or 0)),
        )
        for row in wrong:
            nxt = next((m for m in moves if (m.get("ply") or 0) > (row.get("ply") or 0)), None)
            one = moment(row, nxt, game, f"m{len(out) + 1}")
            if one:
                out.append(one)
                break
    return out


async def read_moments(db: Any, user_id: str, most: int = MOST_MOMENTS) -> List[Dict[str, Any]]:
    """His newest read games, and what went wrong in them. Bounded reads only:
    `games` by date, then `move_observations` for those game ids."""
    from services.player_coach_file import dedupe_games
    from services.standard_chess import without_variants

    found = await db.games.find(
        {"user_id": user_id, "is_analyzed": True}, _GAME,
    ).sort("played_at_utc", -1).limit(MOMENT_GAMES + 8).to_list(None)
    games = [g for g in dedupe_games(without_variants(found))
             if g.get("platform") not in ("coach", "chessguru")][:MOMENT_GAMES]
    if not games:
        return []
    rows = await db.move_observations.find(
        {"user_id": user_id, "game_id": {"$in": [g["game_id"] for g in games]}}, _MOVE,
    ).to_list(None)
    colour = {g["game_id"]: g.get("user_color") for g in games}
    mine = [r for r in rows if r.get("color") in (None, colour.get(r.get("game_id")))]
    return moments_from(games, mine, most)


# --------------------------------------------------------------------------
# the story
# --------------------------------------------------------------------------
def _opinion(page: Mapping[str, Any], evidence: Mapping[str, Any]) -> List[List[Any]]:
    """What the coach thinks, before any board. Only what a reader proved."""
    out: List[List[Any]] = []
    cause = ((evidence.get("losses") or {}).get("cause")) or None
    why = WHY_HE_LOSES.get(str((cause or {}).get("topic"))) if cause else None
    if cause and why:
        out.append([
            "I have been back through your games. The ones you lost mostly go the "
            f"same way: {why}. That was {cause['in_games']} of them.",
        ])

    working = page.get("working_on") or {}
    if working.get("status") == "ready":
        title = str(working.get("title") or "").strip()
        lead = ("So the thing we are working on is " + title[0].lower() + title[1:] + "."
                if title else "Here is what we are working on.")
        said = str(working.get("why") or "").strip()
        out.append([lead + (f" {said}" if said and said != lead else "")])
    elif not out:
        read = (page.get("games") or {}).get("read")
        if read:
            out.append([f"I have read {read} of your games. Here is what I keep seeing."])
    return out


def _moment_words(moments: Sequence[Mapping[str, Any]]) -> List[List[Any]]:
    """The sentence that points at the boards. The first one is open below it;
    the others are words you tap."""
    if not moments:
        return []
    first, rest = moments[0], list(moments[1:])
    line: List[Any] = [
        "Here is one of them, from ",
        {"words": first["words"], "moment": first["id"]},
        f". {first['note']} You played {first['played']['san']}.",
    ]
    out = [line]
    if rest:
        tail: List[Any] = ["It happened again in "]
        for i, one in enumerate(rest):
            if i:
                tail.append(" and in " if i == len(rest) - 1 else ", ")
            tail.append({"words": one["words"], "moment": one["id"]})
        tail.append(". Tap either one and I will show you the position.")
        out.append(tail)
    return out


def _strength(page: Mapping[str, Any]) -> List[List[Any]]:
    for row in (page.get("strengths") or []):
        text = str(row.get("text") or "").strip()
        if text:
            return [["And this is yours, so we keep it: " + text[0].lower() + text[1:]
                     + ("" if text.endswith(".") else ".")]]
    return []


def compose(page: Mapping[str, Any], evidence: Mapping[str, Any],
            moments: Sequence[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    """The whole story, or None when his games do not give one yet.

    Pure: everything it says comes from the three arguments.
    """
    if not moments:
        return None
    said = _opinion(page, evidence)
    if not said:
        return None
    said += _moment_words(moments)
    said += _strength(page)

    shown = moments[0]
    san = shown["played"]["san"]
    what_to_do = str((page.get("working_on") or {}).get("what_to_do") or "").strip()
    return {
        "schema_version": SCHEMA_VERSION,
        "sample": False,
        "said": said,
        "show": shown["id"],
        "moments": {one["id"]: one for one in moments},
        "ask": {
            "id": f"{SURFACE}_{shown['id']}_{san}",
            "question": f"When you played {san} there, what were you looking at? "
                        "Tell me what you remember thinking.",
            "placeholder": "A few words is plenty.",
        },
        "next": {
            "text": (f"Next time, {what_to_do}. " if what_to_do else "")
                    + "Open that game and look at the position again, just before your move.",
            "href": shown["href"],
            "label": "Open the game",
        },
    }


# --------------------------------------------------------------------------
# the example, for a student whose own story is not written yet
# --------------------------------------------------------------------------
def sample_story() -> Optional[Dict[str, Any]]:
    """How this page reads, using the practice talk Home 2 already shows.

    The words and the games belong to a stranger (two public Lichess games,
    every board checked with Stockfish -- smartchesscoach-93 wrote them for
    `backend/data/home_talks_practice.json`). They are read from that one file
    rather than copied, and the page says whose they are, because the story is
    written in the second person and would otherwise read as a student's own.
    """
    import json

    from services import home_talk

    try:
        talks = {t["id"]: t for t in json.loads(home_talk.FILE.read_text(encoding="utf-8"))["talks"]}
        talk = talks["practice_a"]
        opening = {t["id"]: t for t in talk["start"]}
        reply = {t["id"]: t for t in talk["steps"]["a1"]["replies"]["ne5"][0]}
        first, after = opening["a1"], reply["a1b"]
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("progress_two: no sample (%s)", str(exc)[:160])
        return None

    def board(turn: Mapping[str, Any], mid: str, words: str) -> Dict[str, Any]:
        return {"id": mid, "fen": turn["fen"],
                "orientation": "black" if turn.get("orientation") == "black" else "white",
                "last_move": turn.get("last_move") or None,
                "note": turn.get("note") or "", "words": words, "href": None, "when": None}

    return {
        "schema_version": SCHEMA_VERSION,
        "sample": True,
        "label": home_talk.LABEL,
        "said": [
            [" ".join(opening["a0"]["lines"])],
            ["Look at ", {"words": "their game, at move 15", "moment": "m1"},
             f". {first['note']}"],
            [" ".join(reply["a1m"]["lines"])],
            ["The mate itself is ", {"words": "two moves later", "moment": "m2"},
             f". {after['note']}"],
        ],
        "show": "m1",
        "moments": {"m1": board(first, "m1", "their game, at move 15"),
                    "m2": board(after, "m2", "two moves later")},
        "ask": {"id": "progress_2_sample_a1",
                "question": "What would you have played in that position? "
                            "Tell me what you would be looking at.",
                "placeholder": "A few words is plenty."},
        "next": {"text": "This is how the page reads. Your own story goes here once I have "
                         "read a few more of your games.",
                 "href": "/progress", "label": "Today's Progress"},
    }


async def story(db: Any, user_id: str) -> Optional[Dict[str, Any]]:
    """The coach's story for this student, or None. Each read stands alone: one
    store being down costs its own sentence, never the page."""
    from services import progress_student, student_evidence

    page: Dict[str, Any] = {}
    evidence: Dict[str, Any] = {}
    moments: List[Dict[str, Any]] = []
    try:
        page = await progress_student.build(db, user_id) or {}
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("progress_two: progress_student unavailable (%s)", str(exc)[:160])
    try:
        evidence = await student_evidence.read_evidence(db, user_id) or {}
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("progress_two: evidence unavailable (%s)", str(exc)[:160])
    try:
        moments = await read_moments(db, user_id)
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("progress_two: moments unavailable (%s)", str(exc)[:160])
    return compose(page, evidence, moments)


async def save_said(db: Any, user_id: str, question_id: str,
                    question: str, said: str) -> Dict[str, Any]:
    """What the student typed, in the store the rest of the coach already reads.

    The same collection, kind and shape as every other answer
    (services/coaching_conversation_runtime), with `input_mode: "typed"` as the
    only difference, so Game Review, Play With Coach and Coach Chat read this
    exactly as they read a tapped option. No new store. Nothing here grades or
    parses the words.
    """
    from services.coaching_conversation_runtime import REFLECTION_KIND, _evidence_class

    words = " ".join(str(said).split())[:TYPED_MOST]
    if not words:
        raise ValueError("nothing was said")
    now = datetime.now(timezone.utc)
    rid = f"{SURFACE}_typed_{question_id}_{user_id}"
    try:
        evidence_class = await _evidence_class(db, user_id)
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("progress_two: evidence class unavailable (%s)", str(exc)[:160])
        evidence_class = "unknown"
    await db.reflection_sessions.update_one(
        {"reflection_id": rid},
        {"$set": {"reflection_id": rid, "schema_version": SCHEMA_VERSION,
                  "reflection_kind": REFLECTION_KIND, "surface": SURFACE,
                  "user_id": user_id, "updated_at": now, "insight": question_id,
                  "answer": words, "question": question, "evidence_class": evidence_class,
                  "coaching": {"about": f"how they play ({question})", "position_fen": "",
                               "input_mode": "typed", "student_option": words}},
         "$setOnInsert": {"created_at": now}},
        upsert=True,
    )
    # No promise about what happens next: whether another surface reads this is
    # not something this function can know.
    return {"saved": True, "thanks": "Thank you — that helps me more than the moves do."}
