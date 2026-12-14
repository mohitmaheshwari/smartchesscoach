"""Where a topic gets practice when our own games cannot prove one.

docs/home_session_scope.md

THE PROBLEM, MEASURED 2026-10-06. `king_safety` has 151 community puzzles and
341 coach positions and NOT ONE passes verification. It is not a missing
backfill: the admission builder was run against them directly and returned
`generic` for 55 of 60 and `broad/missed_tactic` for the rest, even when
`king_safety` was passed in explicitly.

The reason is that there is no king-safety prover. The builder can prove exact
endgames, forced mate, back-rank mate, free pieces, forks, aligned tactics,
discovered attacks, removal of the defender, piece safety, destination safety
and trapped pieces. Nothing in that list can certify "this position is about
your king being unsafe", so the pipeline correctly refuses to.

And the mate provers cannot rescue them either: of 151 king_safety puzzles,
**none involve mate at all**. They carry a classifier's opinion, not evidence.

THE FIX IS NOT TO CERTIFY OUR OWN POSITIONS. It is to serve positions that
already carry proof. Lichess themes are engine-derived and crowd-rated, and the
supply at a 900-1400 player's level is enormous:

    defensiveMove     34,651     the answer IS a defensive move
    exposedKing       29,469     the king is the reason the position is sharp
    hangingPiece      49,899
    fork              218,813
    discoveredAttack   78,334

A theme is chosen only where the theme's own meaning matches the topic. That
rules out some obvious-looking ones:

    backRankMate   NOT used for king_safety. The solver DELIVERS the mate, so
                   it trains attacking, not defending. The right side of the
                   board matters more than the right word.
    kingsideAttack NOT used for king_safety, for the same reason -- 150,351
                   positions that teach the opposite skill.
"""
from __future__ import annotations

from typing import Dict, Optional, Sequence, Tuple

# topic -> (themes, what the player is told they are practising)
#
# Each entry has to answer: when the solver plays the right move here, what did
# they just practise? If the answer is not the topic, the theme does not belong.
THEMES_FOR_TOPIC: Dict[str, Tuple[Sequence[str], str]] = {
    # The solver must find a DEFENSIVE move -- that is the topic exactly. The
    # exposed-king set is included because the king being open is what makes
    # the position sharp, and the solver is the one who has to deal with it.
    "king_safety": (("defensiveMove", "exposedKing"),
                    "Positions where the right move is a defensive one."),

    # Seeing one move further: the shapes that punish a shallow look.
    "tactical_oversight": (("fork", "discoveredAttack", "skewer"),
                           "Positions where something is hiding one move away."),

    # Kept for completeness; our own pool already serves this one well, so the
    # themes are a fallback rather than the first choice.
    "missed_tactic": (("fork", "pin", "skewer", "discoveredAttack"),
                      "Positions with a tactic to find."),
    "piece_safety": (("hangingPiece",),
                     "Positions where something is loose."),
}

# A player is served puzzles around their own level. Below this a position
# teaches nothing; above it the failure is strength, not the topic.
RATING_BELOW = 150
RATING_ABOVE = 250
DEFAULT_RATING = 1200


# The daily plan's tactic ideas (docs/daily_coach_plan_scope.md): topic
# "theme-<key>" serves one Lichess theme from data/daily_themes.json.
THEME_TOPIC_PREFIX = "theme-"
_DAILY_THEMES: Dict[str, dict] = {}


def daily_themes() -> Dict[str, dict]:
    """key -> {key, theme, median, title, idea, question?}, in ladder order."""
    if not _DAILY_THEMES:
        import json
        from pathlib import Path

        path = Path(__file__).resolve().parent.parent / "data" / "daily_themes.json"
        for row in json.loads(path.read_text(encoding="utf-8"))["themes"]:
            _DAILY_THEMES[row["key"]] = row
    return _DAILY_THEMES


def daily_theme(topic: str) -> dict:
    """The daily theme row for a "theme-<key>" topic, or {}."""
    topic = str(topic or "")
    if not topic.startswith(THEME_TOPIC_PREFIX):
        return {}
    return daily_themes().get(topic[len(THEME_TOPIC_PREFIX):]) or {}


def theme_question(row: dict) -> str:
    """Never claims the idea is on the board now: the puzzle's line uses it,
    and the grader checks the first move."""
    return row.get("question") or f"This puzzle uses the idea: {row['title'].lower()}. Find the first move."


def themes_for(topic: str) -> Sequence[str]:
    row = daily_theme(topic)
    if row:
        return (row["theme"],)
    entry = THEMES_FOR_TOPIC.get(str(topic or ""))
    return entry[0] if entry else ()


def blurb_for(topic: str) -> str:
    row = daily_theme(topic)
    if row:
        return row["idea"]
    entry = THEMES_FOR_TOPIC.get(str(topic or ""))
    return entry[1] if entry else ""


def rating_window(rating: object) -> Tuple[int, int]:
    """The band to draw from, around the player's own rating."""
    try:
        value = int(rating)
    except Exception:
        value = DEFAULT_RATING
    low = max(600, value - RATING_BELOW)
    # Below 600 the top of the window fell under its floor and the query was
    # empty (a 298 player got nothing, 2026-11-18): serve the easiest band.
    return low, max(value + RATING_ABOVE, low + RATING_ABOVE)


def mongo_query(topic: str, rating: object) -> dict:
    """A query for `lichess_puzzles`, or {} when the topic has no themes."""
    themes = themes_for(topic)
    if not themes:
        return {}
    low, high = rating_window(rating)
    return {"themes": {"$in": list(themes)}, "rating": {"$gte": low, "$lte": high}}


# THE QUESTION COMES FROM THE THEME, NOT THE TOPIC.
#
# The first themed king_safety position served was `8/4n3/P1K5/4k3/8/8/8/8` -- a
# king and pawn endgame -- under the topic's authored question, "Your king is the
# problem in this position." That is simply false about that board. A
# `defensiveMove` puzzle promises one thing only: the right move is a defensive
# one. So that is what the player is asked.
#
# This is the printed-question-against-the-grader fault, and it is the third time
# it has come up in this codebase. The rule: say what the evidence licenses and
# nothing more.
QUESTION_FOR_THEME = {
    "defensiveMove": "The right move here is a defensive one. Find it.",
    "exposedKing": "A king is caught in the open here. Find the move that uses it.",
    "fork": "One move here hits two things at once. Find it.",
    "discoveredAttack": "Moving one piece here opens a line behind it. Find the move.",
    "skewer": "Two pieces are on one line, the bigger one in front. Find the move.",
    "pin": "Two pieces are on one line, the smaller one in front. Find the move.",
    "hangingPiece": "Something here is loose. Find the move that takes it.",
}

# Shown when several themes feed one topic and we cannot say which this is.
GENERIC_THEME_QUESTION = "There is one clearly best move here. Find it."


def question_for_themes(themes) -> str:
    """The question honest for the themes this position actually carries."""
    matched = [QUESTION_FOR_THEME[t] for t in (themes or ())
               if t in QUESTION_FOR_THEME]
    # Exactly one known theme means we can be specific. More than one and the
    # specific sentence might describe the other one.
    return matched[0] if len(matched) == 1 else GENERIC_THEME_QUESTION


# A THEME IS A LABEL; THE BOARD MUST CARRY THE TOPIC. (2026-12-14)
#
# Mohit, on /training/theme/king_safety: "this is not king safety at all". The
# position was a defensiveMove puzzle where White wins a bishop with Bxe5 and
# Rxf6+ -- no king is in danger. `$in` on ("defensiveMove", "exposedKing")
# takes any position carrying either label, and defensiveMove means only "a
# precise move is needed to keep an advantage", about any piece at all.
#
# So a king_safety position must show, on the board, that a king is the point:
#
#   mating_net  the puzzle's own line ends in checkmate;
#   stops_mate  the side to move would be mated next move if it passed, and
#               the answer stops that mate.
#
# A line that merely gives checks on the way to winning a piece is neither.

MATING_NET = "mating_net"
STOPS_MATE = "stops_mate"

QUESTION_FOR_KING_POINT = {
    MATING_NET: "This position ends in checkmate. Find the first move.",
    STOPS_MATE: "Your opponent threatens checkmate. Find the move that stops it.",
}


def _mate_in_one(board) -> bool:
    for move in list(board.legal_moves):
        if not board.gives_check(move):
            continue
        board.push(move)
        mate = board.is_checkmate()
        board.pop()
        if mate:
            return True
    return False


def king_point(board, solution: Sequence[str]) -> Optional[str]:
    """Why a king's safety is the point of this position, or None.

    `board` has the solver to move; `solution` is the solver's line from
    there, the solver's first move first. Board facts only, no engine.
    """
    import chess

    try:
        moves = [chess.Move.from_uci(str(u)) for u in solution]
    except (ValueError, TypeError):
        return None
    if not moves or moves[0] not in board.legal_moves:
        return None

    end = board.copy(stack=False)
    for move in moves:
        if move not in end.legal_moves:
            end = None
            break
        end.push(move)
    if end is not None and end.is_checkmate():
        return MATING_NET

    if board.is_check():
        return None
    passed = board.copy(stack=False)
    passed.push(chess.Move.null())
    if not _mate_in_one(passed):
        return None
    answered = board.copy(stack=False)
    answered.push(moves[0])
    return None if _mate_in_one(answered) else STOPS_MATE


# topic -> the board check its positions must pass. A topic not listed here
# is served on its themes alone.
TOPIC_CHECKS = {"king_safety": king_point}


def topic_point(topic: str, board, solution: Sequence[str]):
    """(fits, why). `why` is the check's own reason, or None when the topic has
    no check. A topic without a check always fits."""
    check = TOPIC_CHECKS.get(str(topic or ""))
    if check is None:
        return True, None
    why = check(board, solution)
    return why is not None, why


def question_for_position(themes, why: Optional[str]) -> str:
    """The board check's own question when there is one, else the theme's."""
    return QUESTION_FOR_KING_POINT.get(why) or question_for_themes(themes)
