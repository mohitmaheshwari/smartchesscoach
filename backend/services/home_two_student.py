"""Home 2 about this student: one moment out of his newest game.

Mohit, through ad, 10 Dec: Home 2 was two written talks about strangers, and
it stayed that way while the AI letter was being built. It does not have to.
Progress 2 already finds the moments in a student's own games, so Home 2 shows
one of them: what I saw, the board, one question, one reply that teaches, then
a game.

Three rules this file keeps:
  - It is the newest game, because that is the one he remembers playing.
  - Progress 2 is the whole picture, so it leaves this moment out
    (`progress_two.story` skips it). The student never meets the same board
    twice in one evening.
  - No moment, no talk: the caller falls back to the written practice talk,
    which says whose games it is about.

Nothing here judges chess. The board, the move and the note are
`progress_two.moment`'s, every one of them read off the position; this file
adds the coach's habit to practise, which is keyed to what the detector said
and nothing finer.
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Any, Dict, List, Mapping, Optional, Sequence

import chess

logger = logging.getLogger(__name__)

SURFACE = "home_2"
MINE = "mine"

# The habit behind the kind of mistake, not the mistake. One line, because it
# is said once and then he plays.
TEACH = {
    "piece_safety": "Before you let go of a piece, ask one thing: can anything "
                    "take it where it is going?",
    "missed_tactic": "When a move of yours forces an answer, look for the one "
                     "that hits two things at once.",
    "missed_fork": "When a move of yours forces an answer, look for the one "
                   "that hits two things at once.",
    "king_safety": "Before you go after their king, look at what is pointing "
                   "at yours.",
    "opponent_threats": "After their move, ask what it was for before you "
                        "carry on with your own plan.",
    "calculation_depth": "After the move you want to play, ask what their best "
                         "answer is, and then what you would do about it.",
    "tactical_oversight": "After the move you want to play, ask what their best "
                          "answer is, and then what you would do about it.",
    "piece_activity": "When a piece has nothing to do, give it a job before "
                      "you start anything else.",
    "pawn_structure": "A pawn cannot come back. Before you push one, look at "
                      "the squares it stops guarding.",
    "opening_knowledge": "Early on, get your pieces out and your king safe "
                         "before you go hunting.",
    "endgame_technique": "With few pieces left your king is a piece. Walk it "
                         "forward before the pawns run.",
}
GENERAL_TEACH = "Before each move, ask what they can do to you next."
# When his move let them checkmate him, the habit is about checks, whatever
# label the detector put on the move (Mohit, 13 Dec: Rxf7 allowed Re1#).
MATE_TEACH = "Before you move a piece, look at every check they get next."
BACK_RANK_TEACH = (MATE_TEACH + " When your own pawns box your king in, "
                   "push one of them early so it has a square to run to.")

# The three answers, and what the coach says back first. Short: the teaching
# line is the point, and this only shows it was heard.
CHOICES = [
    {"id": "plan", "label": "I had a plan"},
    {"id": "missed", "label": "I did not see it"},
    {"id": "unsure", "label": "I am not sure"},
]
HEARD = {
    "plan": "A plan is the right thing to have.",
    "missed": "That happens to all of us.",
    "unsure": "That is a fair answer.",
}
HEARD_TYPED = "Thank you. That tells me more than the move does."

# Which taker a coach names when more than one can do it: the cheapest. The
# king is last on purpose -- `first_steps.VALUE` scores it 0, which would make
# "their king can take it" the answer whenever the king is one of them.
WORTH = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3,
         chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 10}

# What the coach says back to each answer, before anything else.
WONDERED = "What were you hoping they would do?"
SHOW_ME = "Which of their pieces can take it?"
# The words beside the tap say what the tap does: the piece to play is one of
# THEIRS, which "play it on the board" never said (ad, 10 Dec).
PLAY_IT = "Show me: play their move on the board."
SHOW_MATE = "Which move of theirs is checkmate?"

ASK = "s1q"        # when you played Nxe5, what were you looking at?
AGAIN = "s1q2"     # what were you hoping they would do?
BOARD = "s1b"      # the same position, to be answered with a move
BOARD_ASK = "s1bq"
TAKEN = "s1t"      # the same board with the piece actually gone
PLAY = "s1p"


def _position(one: Mapping[str, Any]) -> Optional[tuple]:
    """The position the student left behind, and the move that made it."""
    uci = str(((one or {}).get("played") or {}).get("uci") or "")
    try:
        board = chess.Board(str((one or {}).get("fen")))
        played = chess.Move.from_uci(uci)
        if played not in board.legal_moves:
            return None
        board.push(played)
    except (ValueError, TypeError):
        return None
    return board, played


def _after(one: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The position the student left behind, in the page's own words."""
    found = _position(one)
    if not found:
        return None
    board, played = found
    return {"fen": board.fen(), "last_move": [played.uci()[:2], played.uci()[2:4]]}


def _wins_it(board: chess.Board, square: int, target: int) -> bool:
    """Does taking on `target` from `square` really win the piece?

    Read off this position and one answer deep, which is as far as a board
    can be said to show it: the capture must be legal, and then either he
    cannot take back, or taking back still leaves them ahead. A piece that
    only trades itself for his has not won it, so it is not an answer the
    coach calls right.
    """
    move = chess.Move(square, target)
    if move not in board.legal_moves:
        return False
    worth = WORTH[board.piece_type_at(target)]
    cost = WORTH[board.piece_type_at(square)]
    board.push(move)
    try:
        back = any(m.to_square == target for m in board.legal_moves)
    finally:
        board.pop()
    return worth > cost if back else True


def _loose(one: Optional[Mapping[str, Any]]) -> Optional[tuple]:
    """The position after his move, and the piece of his left loose in it.

    The same test the note under the board is written from
    (`progress_two.can_be_won`: a legal capture that comes out ahead). When
    his move allowed a mate, that is the moment, and no piece is asked about.
    """
    from services.progress_two import can_be_won

    if (one or {}).get("mate"):
        return None
    found = _position(one)
    if not found:
        return None
    board, played = found
    target = played.to_square
    his = board.piece_at(target)
    if his is None or his.color == board.turn or not can_be_won(board, target):
        return None
    return board, played, target, his


def winners(one: Optional[Mapping[str, Any]]) -> List[Dict[str, str]]:
    """Every piece of theirs that really wins it, cheapest first.

    More than one of them may: when the piece is simply loose, each of its
    attackers wins it, and calling any of those "not that one" would be
    false (ad, 10 Dec). The cheapest is the one the coach names first.
    """
    found = _loose(one)
    if not found:
        return []
    board, _played, target, _his = found
    squares = sorted((square for square in board.attackers(board.turn, target)
                      if _wins_it(board, square, target)),
                     key=lambda sq: WORTH[board.piece_type_at(sq)])
    return [{"from": chess.square_name(square),
             "to": chess.square_name(target),
             "theirs": chess.piece_name(board.piece_type_at(square))}
            for square in squares]


def taker(one: Optional[Mapping[str, Any]]) -> Optional[Dict[str, str]]:
    """The one the coach names: the cheapest piece of theirs that wins it.

    Read off the position after his move and nowhere else -- the piece must
    really be loose there (the same `is_hanging` the note is written from),
    and the capture must win it. None means the board cannot show this, and
    then the coach says what it said before (ad, 10 Dec).
    """
    found = _loose(one)
    hits = winners(one)
    if not found or not hits:
        return None
    board, played, target, his = found
    first = dict(hits[0])
    first.update({
        "his": chess.piece_name(his.piece_type),
        "orientation": "black" if his.color == chess.BLACK else "white",
        "fen": board.fen(),
        "side_to_move": "black" if board.turn == chess.BLACK else "white",
        "last_move": [played.uci()[:2], played.uci()[2:4]],
    })
    return first


def taken_board(one: Optional[Mapping[str, Any]],
                hit: Mapping[str, str]) -> Optional[Dict[str, Any]]:
    """The same board with the piece he found actually taken.

    When he gets it right the capture stays on the board, so he is looking at
    what it costs while the coach says so; when he gets it wrong nothing is
    sent and the board springs back to the position, which is where he has to
    look again (ad, 10 Dec).
    """
    found = _loose(one)
    if not found:
        return None
    board, _played, _target, his = found
    try:
        move = chess.Move(chess.parse_square(hit["from"]), chess.parse_square(hit["to"]))
    except (ValueError, KeyError, TypeError):
        return None
    if move not in board.legal_moves:
        return None
    board.push(move)
    return {"id": TAKEN, "kind": "moment", "replaces": "s1",
            "fen": board.fen(),
            "orientation": "black" if his.color == chess.BLACK else "white",
            "last_move": [hit["from"], hit["to"]]}


def turns_for(one: Mapping[str, Any]) -> Optional[List[Dict[str, Any]]]:
    """What the coach opens with. None when the board cannot be read."""
    after = _after(one)
    san = ((one.get("played") or {}).get("san")) or ""
    if not after or not san:
        return None
    when = one.get("when")
    return [
        {"id": "s0", "kind": "say", "lines": [
            f"I have just been through your game on {when}." if when
            else "I have just been through your newest game.",
            "One moment in it is worth a minute of yours.",
        ]},
        {"id": "s1", "kind": "moment",
         "fen": after["fen"],
         "orientation": "black" if one.get("orientation") == "black" else "white",
         "last_move": after["last_move"],
         "note": one.get("note") or "",
         "href": one.get("href") or None},
        {"id": ASK, "kind": "ask",
         "text": question(one, san),
         "input": "choice",
         "choices": [dict(one) for one in CHOICES]},
    ]


def question(one: Mapping[str, Any], san: str) -> str:
    """The first question. It may not rest on anything the board does not
    show: after a move that allowed mate, it asks about that, not about a
    piece (Mohit, 13 Dec)."""
    mate = one.get("mate") or None
    if mate and mate.get("line"):
        return f"When you played {san}, did you look at what {mate['by']} could do on {mate['line']}?"
    if mate:
        return f"When you played {san}, did you look at every check {mate['by']} could give?"
    return f"When you played {san}, what were you looking at?"


def _mate_board(one: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The position after his move with their mating move drawn on it."""
    mate = (one or {}).get("mate") or None
    after = _after(one) if mate else None
    if not after:
        return None
    uci = str(mate.get("uci") or "")
    note = (f"{mate['san']} is checkmate." if mate.get("in_one")
            else f"{mate['san']} starts a checkmate you cannot stop.")
    return {"id": BOARD, "kind": "moment", "replaces": "s1",
            "fen": after["fen"],
            "orientation": "black" if one.get("orientation") == "black" else "white",
            "last_move": after["last_move"],
            "arrows": [[uci[:2], uci[2:4], "red"]],
            "note": note,
            "href": one.get("href") or None}


def _label(choice: str) -> str:
    return next((one["label"] for one in CHOICES if one["id"] == choice), "")


def _you(turn_id: str, said: str) -> Dict[str, Any]:
    """His answer, back in his own words. The page reads it as the line
    between what has been said and what is still open."""
    return {"id": f"{turn_id}:you", "kind": "student", "said": said}


# Labels whose habit names a tactic the board must show first. Taught at
# 24.Nxf1, where nothing hit two things at once, it was false (tester, 14 Dec).
NEEDS_PROOF = {"missed_tactic", "missed_fork"}
LESSON = "s1l"     # the better move, drawn on the board before his move


def habit(one: Optional[Mapping[str, Any]]) -> str:
    """The habit behind this mistake. Public because Progress 2 says it in
    the same words rather than keeping a second copy (ad, 10 Dec).

    In order: the mate his move allowed; the reason the review card proved
    for this move (services/moment_reason); the detector's label, except a
    label that names a tactic the board has not shown."""
    mate = (one or {}).get("mate") or None
    if mate:
        return BACK_RANK_TEACH if mate.get("back_rank") else MATE_TEACH
    reason = (one or {}).get("reason") or None
    if reason and reason.get("habit"):
        return reason["habit"]
    pattern = str((one or {}).get("pattern") or "")
    if pattern in NEEDS_PROOF:
        return GENERAL_TEACH
    return TEACH.get(pattern, GENERAL_TEACH)


def better(one: Optional[Mapping[str, Any]]) -> str:
    """The better move and its line in words, for the replies whose board
    already shows something else (their capture). Empty when nothing is
    proved for this move."""
    reason = (one or {}).get("reason") or None
    if not reason or (one or {}).get("mate"):
        return ""
    line = reason.get("line") or []
    words = f"{reason['best_san']} was better."
    if len(line) > 1:
        words += " One way it goes: " + ", ".join(line) + "."
    return words


def _lesson(one: Optional[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """After he answers: the better move on the board and the line, when the
    review card's prover stands behind a reason for this move."""
    from services.moment_reason import lesson_board

    if not one or one.get("mate"):
        return []
    shown = lesson_board(one, LESSON)
    return [shown] if shown else []


# Every lesson Home 2 can teach, under the short key its "Play a game" link
# carries, and the name the game shows it under ("Today we're working on
# ..."). The words are the constants above and in moment_reason, never a
# copy: the game takes them from here (tester, 14 Dec: Home 2 taught one
# thing and the game it opened worked on another).
def _lesson_list() -> List[tuple]:
    from services import moment_reason as mr

    return [
        ("piece", mr.PIECE_HABIT, "Keeping each piece safe where it lands"),
        ("their_checks", mr.CHECK_HABIT, "The checks they get next"),
        ("captures", mr.CAPTURE_HABIT, "The captures you have"),
        ("your_checks", mr.OWN_CHECK_HABIT, "The checks you can give"),
        ("threats", mr.THREAT_HABIT, "Moves that threaten something of theirs"),
        ("mate", MATE_TEACH, "The checks they get next"),
        ("back_rank", BACK_RANK_TEACH, "Giving your king a square to run to"),
        ("general", GENERAL_TEACH, "What they can do to you next"),
        ("missed_tactic", TEACH["missed_tactic"], "Moves that hit two things at once"),
        ("king_safety", TEACH["king_safety"], "What is pointing at your king"),
        ("opponent_threats", TEACH["opponent_threats"], "What their move is for"),
        ("calculation_depth", TEACH["calculation_depth"], "Their best answer to your move"),
        ("piece_activity", TEACH["piece_activity"], "Giving every piece a job"),
        ("pawn_structure", TEACH["pawn_structure"], "Thinking before a pawn push"),
        ("opening_knowledge", TEACH["opening_knowledge"], "Getting your pieces out first"),
        ("endgame_technique", TEACH["endgame_technique"], "Using your king in the endgame"),
    ]


# The one lesson the destination-safety checker in the game watches for.
PIECE_LESSON = "piece"


def lesson_key(one: Optional[Mapping[str, Any]]) -> Optional[str]:
    """The key of the lesson Home 2 teaches for this moment."""
    words = habit(one)
    for key, text, _ in _lesson_list():
        if text == words:
            return key
    return None


def lesson_for(key: Any) -> Optional[Dict[str, Any]]:
    """The lesson behind a key from the link, or None for anything not on
    the list: the browser sends the key, never the words."""
    if not isinstance(key, str):
        return None
    for known, text, label in _lesson_list():
        if known == key:
            return {"key": known, "label": label, "instruction_text": text,
                    "piece_safety": known == PIECE_LESSON}
    return None


def _play_href(one: Optional[Mapping[str, Any]]) -> str:
    key = lesson_key(one)
    return f"/play-with-coach-2?lesson={key}" if key else "/play-with-coach-2"


def _then_a_game(lines: Sequence[str],
                 one: Optional[Mapping[str, Any]] = None) -> List[Dict[str, Any]]:
    """The last thing the coach says, and the two places to go. "Play a game"
    carries the lesson just taught, so the game works on the same thing."""
    return [
        {"id": "s1r", "kind": "say", "lines": [line for line in lines if line]},
        {"id": PLAY, "kind": "ask",
         "text": "Shall we put it to work?",
         "input": "choice",
         # And, once, where the rest of it is. Progress 2 is the whole
         # picture; this page is one moment out of one game (ad, 10 Dec).
         "choices": [
             {"id": "play", "label": "Play a game", "href": _play_href(one)},
             {"id": "whole", "label": "See what I think of your chess",
              "href": "/progress-2"},
         ]},
    ]


def reply_turns(one: Optional[Mapping[str, Any]], choice: str, said: str) -> List[Dict[str, Any]]:
    """The answer to what he actually said.

    Four answers, four replies (ad, 10 Dec). The two that look at the board
    need the board to show one thing -- which of their pieces could take his
    -- so when it cannot, they fall back to what the coach said before. The
    reply is never longer than one extra step, and the step always ends at a
    game.
    """
    them = taker(one)
    mine = _you(ASK, said or _label(choice) or "I am not sure")

    if said:
        # His own words. Nothing is read into them, and nothing is asked back:
        # he has just told the coach what it wanted to know.
        return [mine] + _lesson(one) + _then_a_game([HEARD_TYPED, habit(one)], one)

    if choice == "plan":
        # A plan is a thing to ask about, not to correct.
        return [mine,
                {"id": "s1h", "kind": "say", "lines": [HEARD["plan"]]},
                {"id": AGAIN, "kind": "ask", "text": WONDERED,
                 "input": "choice", "choices": []}]

    mate = (one or {}).get("mate") or None
    if mate and choice in ("missed", "unsure"):
        shown = _mate_board(one)
        if mate.get("in_one") and choice == "unsure" and shown:
            # Not sure is a place to look: the same board, and he finds it.
            shown = dict(shown, arrows=[], input="move",
                         note="Look at every check they have.",
                         side_to_move="black" if mate["by"] == "Black" else "white")
            return [mine,
                    {"id": "s1h", "kind": "say", "lines": [HEARD["unsure"]]},
                    shown,
                    {"id": BOARD_ASK, "kind": "ask", "text": SHOW_MATE,
                     "input": "move", "move_prompt": PLAY_IT}]
        if shown:
            return [mine, {"id": "s1h", "kind": "say", "lines": [HEARD[choice]]},
                    shown] + _then_a_game([habit(one)], one)

    if choice == "missed" and them:
        # He did not see it, so it is shown rather than described: the arrow
        # is their piece and the square it can take on, both off the board.
        return [mine,
                {"id": "s1h", "kind": "say", "lines": [HEARD["missed"]]},
                {"id": BOARD, "kind": "moment", "replaces": "s1",
                 "fen": them["fen"], "orientation": them["orientation"],
                 "last_move": them["last_move"],
                 "arrows": [[them["from"], them["to"], "red"]],
                 "note": f"Their {them['theirs']} on {them['from']} can take it.",
                 "href": (one or {}).get("href") or None}] + _then_a_game([better(one), habit(one)], one)

    if choice == "unsure" and them:
        # Not sure is a place to look, not a place to be told. One small
        # question about this board, answered on the board.
        return [mine,
                {"id": "s1h", "kind": "say", "lines": [HEARD["unsure"]]},
                {"id": BOARD, "kind": "moment", "replaces": "s1",
                 "fen": them["fen"], "orientation": them["orientation"],
                 "last_move": them["last_move"],
                 "side_to_move": them["side_to_move"],
                 "note": f"Your {them['his']} is on {them['to']}.",
                 "input": "move"},
                {"id": BOARD_ASK, "kind": "ask", "text": SHOW_ME,
                 "input": "move", "move_prompt": PLAY_IT}]

    # No piece of his to point at: the better move and its line, when the
    # card proved one, then the habit.
    return [mine] + _lesson(one) + _then_a_game([HEARD.get(choice, HEARD["unsure"]), habit(one)], one)


def after_the_second_question(one: Optional[Mapping[str, Any]],
                              turn_id: str,
                              payload: Mapping[str, Any]) -> Optional[List[Dict[str, Any]]]:
    """The end of the talk, once the extra step has been answered."""
    if turn_id == AGAIN:
        said = str(payload.get("said") or "").strip()
        if not said:
            return None
        return [_you(AGAIN, said)] + _lesson(one) + _then_a_game([HEARD_TYPED, habit(one)], one)

    mate = (one or {}).get("mate") or None
    if turn_id in (BOARD, BOARD_ASK) and mate and mate.get("in_one"):
        return _mate_answer(one, mate, payload)

    if turn_id in (BOARD, BOARD_ASK):
        them = taker(one)
        played = str(payload.get("move") or "")
        san = str(payload.get("move_san") or "").strip()
        if not them or len(played) < 4:
            return None
        # Any of them that really wins it is right, not only the one the
        # coach would have named. "Not that one" is for a piece that cannot
        # take it, or that loses by taking it (ad, 10 Dec).
        hit = next((w for w in winners(one)
                    if played[:2] == w["from"] and played[2:4] == w["to"]), None)
        found = (f"Yes, their {hit['theirs']} can take it." if hit else
                 f"Not that one. It is their {them['theirs']} on {them['from']}.")
        shown = taken_board(one, hit) if hit else None
        return ([_you(BOARD_ASK, san or played)] + ([shown] if shown else [])
                + _then_a_game([found, better(one), habit(one)], one))

    return None


def conversation_id(one: Mapping[str, Any], today: Optional[date] = None) -> str:
    """The same id all day, so coming back to the tab does not start it again."""
    return ":".join([MINE, str(one.get("game_id") or ""), str(one.get("ply")),
                     (today or date.today()).isoformat()])


def is_mine(conversation_id_value: Any) -> bool:
    return str(conversation_id_value or "").startswith(MINE + ":")


def _said_of(conversation_id_value: Any) -> tuple:
    bits = str(conversation_id_value or "").split(":")
    return (bits[1] if len(bits) > 1 else "", bits[2] if len(bits) > 2 else "")


async def talk(db: Any, user_id: str) -> Optional[Dict[str, Any]]:
    """His own talk, or None when his games do not give one."""
    from services import progress_two

    try:
        one = await progress_two.newest_moment(db, user_id)
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("home_two_student: no moment for %s (%s)", user_id, str(exc)[:160])
        return None
    if not one:
        return None
    turns = turns_for(one)
    if not turns:
        return None
    cid = conversation_id(one)
    # What he has already answered today, said back in order, so a reload
    # carries on from his answer instead of asking again (tester, 14 Dec).
    for payload in await _answers_so_far(db, user_id, cid):
        turns.extend(_reply(one, payload))
    return {"id": cid, "mine": True, "turns": turns}


async def _answers_so_far(db: Any, user_id: str, cid: str) -> List[Dict[str, Any]]:
    try:
        rows = await db.reflection_sessions.find(
            {"user_id": user_id, "surface": SURFACE, "conversation_id": cid},
            {"_id": 0, "payload": 1, "created_at": 1},
        ).sort("created_at", 1).to_list(length=10)
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("home_two_student: answers unread (%s)", str(exc)[:160])
        return []
    return [r["payload"] for r in rows if isinstance(r.get("payload"), Mapping)]


async def _remember(db: Any, user_id: str, one: Mapping[str, Any],
                    cid: str, payload: Mapping[str, Any]) -> None:
    """His answer, in the store every coaching answer already goes to
    (`reflection_sessions`, the same kind and shape as progress_two.save_said),
    keyed by the talk and the question so answering twice keeps one row."""
    from datetime import datetime, timezone

    from services.coaching_conversation_runtime import REFLECTION_KIND

    turn_id = str(payload.get("turn_id") or "")
    keep = {k: payload[k] for k in ("turn_id", "choice", "said", "move", "move_san")
            if payload.get(k) not in (None, "")}
    said = str(keep.get("said") or "")[:2000]
    if said:
        keep["said"] = said
    mode = "typed" if said else ("board" if keep.get("move") else "tapped")
    now = datetime.now(timezone.utc)
    try:
        await db.reflection_sessions.update_one(
            {"reflection_id": f"{SURFACE}_{cid}_{turn_id}_{user_id}"},
            {"$set": {"reflection_id": f"{SURFACE}_{cid}_{turn_id}_{user_id}",
                      "reflection_kind": REFLECTION_KIND, "surface": SURFACE,
                      "user_id": user_id, "conversation_id": cid, "payload": keep,
                      "updated_at": now, "insight": turn_id,
                      "answer": said or keep.get("move_san") or _label(str(keep.get("choice") or "")),
                      "coaching": {"about": f"the move {((one.get('played') or {}).get('san'))}",
                                   "position_fen": str(one.get("fen") or ""),
                                   "input_mode": mode,
                                   "student_option": said or str(keep.get("choice") or keep.get("move") or "")}},
             "$setOnInsert": {"created_at": now}},
            upsert=True,
        )
    except Exception as exc:                                   # noqa: BLE001
        # Not remembering is not a reason to stop talking.
        logger.warning("home_two_student: answer not kept (%s)", str(exc)[:160])


async def _the_moment_again(db: Any, user_id: str, conversation: Any) -> Optional[Dict[str, Any]]:
    """The moment this talk is about, looked up again. None if his newest
    game has changed under him, and then the coach claims nothing about it."""
    from services import progress_two

    game_id, ply = _said_of(conversation)
    try:
        for found in await progress_two.read_moments(db, user_id, most=1, order="age"):
            if str(found.get("game_id")) == game_id and str(found.get("ply")) == ply:
                return found
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("home_two_student: moment gone for %s (%s)", user_id, str(exc)[:160])
    return None


async def answer(db: Any, user_id: str, payload: Mapping[str, Any]) -> Dict[str, Any]:
    """What the coach says back. No turns means the talk is done for today."""
    turn_id = str(payload.get("turn_id") or "")
    # A move is played ON THE BOARD, so it arrives under the board's own id,
    # not the question's: the question beside it only holds the words. Taking
    # BOARD_ASK alone ended the talk the moment he found the piece.
    if turn_id == BOARD:
        turn_id = BOARD_ASK
    if turn_id not in (ASK, AGAIN, BOARD_ASK):
        return {"turns": []}
    one = await _the_moment_again(db, user_id, payload.get("conversation_id"))
    turns = _reply(one, {**payload, "turn_id": turn_id})
    if turns and one:
        await _remember(db, user_id, one, str(payload.get("conversation_id")),
                        {**payload, "turn_id": turn_id})
    return {"turns": turns}


def _reply(one: Optional[Mapping[str, Any]], payload: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """What the coach says back to one answer. Pure, so a saved answer gets
    the same reply after a reload as it got when it was given."""
    turn_id = str(payload.get("turn_id") or "")
    if turn_id == ASK:
        return reply_turns(one, str(payload.get("choice") or ""),
                           str(payload.get("said") or "").strip())
    # The second step of the two replies that have one. Nothing to say to an
    # answer that did not arrive, so the talk waits rather than moving on.
    return after_the_second_question(one, turn_id, payload) or []


def _mate_answer(one: Mapping[str, Any], mate: Mapping[str, Any],
                 payload: Mapping[str, Any]) -> Optional[List[Dict[str, Any]]]:
    """His try at their mating move, judged on the board: any move that is
    checkmate there is right, not only the one the coach found."""
    played = str(payload.get("move") or "")
    san = str(payload.get("move_san") or "").strip()
    found = _position(one)
    if not found or len(played) < 4:
        return None
    board, _ = found
    try:
        move = chess.Move.from_uci(played[:5])
    except ValueError:
        return None
    right = False
    if move in board.legal_moves:
        board.push(move)
        right = board.is_checkmate()
        board.pop()
    said = "Yes, that is checkmate." if right else f"Not that one. It is {mate['san']}."
    shown = None
    if right:
        board.push(move)
        shown = {"id": TAKEN, "kind": "moment", "replaces": "s1", "fen": board.fen(),
                 "orientation": "black" if one.get("orientation") == "black" else "white",
                 "last_move": [played[:2], played[2:4]]}
    return ([_you(BOARD_ASK, san or played)] + ([shown] if shown else [])
            + _then_a_game([said, habit(one)], one))
