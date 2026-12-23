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
    "saw_misjudged": "Then it came down to working out what happens next.",
}
# "I saw it, but judged it wrong": always one of the follow-up's choices, so a
# student who saw the danger and got the sum wrong can say so (9G-R148 gate,
# 18 Dec: the follow-up offered only aims and "not sure"). Read as
# "miscalculated" (objective_reading._MISCALC_ANSWERS).
MISJUDGED = {"id": "saw_misjudged", "label": "I saw it, but I judged it wrong"}


def missed_heard(them: Mapping[str, Any]) -> str:
    """"I did not see my bishop could be taken", said back with the piece the
    board names as the taker (taker()), then the same kindness as before. The
    fixed line alone read the same for any answer (22 Dec)."""
    theirs, his = them.get("theirs"), them.get("his")
    if not theirs or not his:
        return HEARD["missed"]
    return f"You did not see that their {theirs} could take your {his}. {HEARD['missed']}"
_SAW_IT_IDS = ("saw", "considered", "saw_misjudged")
# A typed answer said back after a reload. His words are not kept (Ask your
# coach, Home 1, signed by Mohit 17 Dec: keep only the reading), so they are
# never replaced by a choice he did not tap.
OWN_WORDS = "You answered in your own words."
# Retired 14 Dec: every typed answer got this and nothing else (the Qd4
# talk). Typed answers are read on the board now (read_said). Kept so an old
# test or page that names it still imports.
HEARD_TYPED = "Thank you. That tells me more than the move does."

# The answers built from the board (MASTER_COACHING_EXPERIENCE.md, sections 22
# and 23). Each one rests on something the position shows: what the move did
# (a capture, a check, a new attack) and what it left (a piece that can be won,
# a mate). Nothing is offered that the board does not prove; when it proves
# nothing, the three answers above stay.
SAW_ASK = "What did you expect after their {theirs} took it?"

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
AGAIN = "s1q2"     # what did you expect after their knight took it?
WONDER = "s1q2w"  # what were you hoping they would do? (his own move, read like s1q)
BOARD = "s1b"      # the same position, to be answered with a move
BOARD_ASK = "s1bq"
TAKEN = "s1t"      # the same board with the piece actually gone
PLAY = "s1p"
# His own words, read on the board (services/said_on_board.py; HOME_AND_MY_
# COACH.md sections 16-18). "I was setting up mate on f2" is checked, said
# back, and then what THEY could do is looked at -- never "thank you" and the
# same advice again (the Qd4 talk, 14 Dec).
SHOW = "s1v"       # his idea, shown on the board: the move he had in mind
SHOW_ASK = "s1vq"
FOLLOW = "s1q3"    # one follow-up in words when his words name nothing to check
SHOW_IT = "Show me: play the move you had in mind."
FOLLOW_ASK = "Which of these comes closest?"
FOLLOW_CLOCK_ASK = "Was it the clock, or something on the board?"
KEPT = "Thank you. I will keep that in mind."
# The clock, as move_observations flagged this move (move_observation_deriver
# _classify_time_flag). Each answer is offered only when its flag is there.
CLOCK_CHOICES = {
    "time_pressure_blunder": {"id": "clock_low", "label": "I had very little time left"},
    "snap_decision": {"id": "clock_fast", "label": "I played it quickly"},
    "slow_paralysis": {"id": "clock_long", "label": "I thought about it for a long time"},
}
CLOCK_HEARD = {
    "clock_low": "Little time makes everything harder. One quick look at what they can take is still worth it.",
    "clock_fast": "Quick moves are fine when nothing is attacked. This one needed one more look.",
    "clock_long": "When a long think still goes wrong, the look was usually in the wrong place.",
}
LOW_CLOCK_SECONDS = 30   # the same line time_pressure_blunder draws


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


# The ways coach memory teaches a topic (coaching_relationship.next_method,
# its METHOD contract): coach memory owns which one, this file owns the words.
# Only the opening line and the ending change; the board and the question stay.
METHODS = ("explain_idea", "own_game_positions", "play_out_the_line", "decision_talk", "training_game")
METHOD_IDEA = "s0i"
# True whatever showed he knows it: a lesson done alone, the diagnostic, or a
# checkpoint game with the coach (coach games write shown_independently since
# R106, so "in puzzles" could be untrue; coordinator, 14 Dec).
OWN_GAME_OPENING = ("You have got this right on your own before. "
                    "In your games it still slips, so let us look at yours.")
_TIMES = {1: "once", 2: "twice", 3: "three times", 4: "four times", 5: "five times",
          6: "six times", 7: "seven times", 8: "eight times", 9: "nine times", 10: "ten times"}


def looked_before(count: Any) -> str:
    """How often this topic was talked about before, in words (no numbers on
    the page). Without a count: "before"."""
    try:
        n = int(count or 0)
    except (TypeError, ValueError):
        n = 0
    if n <= 0:
        return "We have looked at this before."
    return f"We have looked at this {_TIMES.get(n, 'many times')}."


def method_of(one: Optional[Mapping[str, Any]]) -> Optional[str]:
    """The method this talk follows. Playing the line out needs a proved line
    (the reason board); without one the talk explains the idea instead."""
    method = (one or {}).get("method")
    if method not in METHODS:
        return None
    if method == "play_out_the_line" and not _lesson(one):
        return "explain_idea"
    return method


def _shaped(one: Optional[Mapping[str, Any]], turn_id: str,
            turns: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The reply's ending, by method (coach memory's METHOD contract).

      own_game_positions  he knows the idea: no rule said again, no line board,
                          and the only way on is a game
      training_game       the same lesson twice already: say how often, then
                          only a game
      play_out_the_line   the better line is played on the board in the reply
                          to his first answer, when it was not already

    Under the first two, the rule stays when nothing else in the reply says
    why (gives_why): a reply is never left with no teaching in it.
    """
    method = method_of(one)
    if not method or not turns:
        return turns
    rule = habit(one)
    kept = [t for t in turns if not (method == "own_game_positions" and t.get("id") == LESSON)]
    # The rule is not said again only when something else in the reply says
    # why. Dropped with nothing in its place, the reply was "That happens to
    # all of us. h3 was better." and no teaching at all (22 Dec).
    drop_rule = gives_why(kept, rule)
    out: List[Dict[str, Any]] = []
    for t in kept:
        if t.get("id") == "s1r" and method in ("own_game_positions", "training_game"):
            lines = [x for x in t.get("lines") or [] if x != rule or not drop_rule]
            if method == "training_game":
                lines.append(f"{looked_before((one or {}).get('talked_before'))} {TRY_IN_GAME}")
            t = dict(t, lines=lines)
        if t.get("id") == PLAY and method in ("own_game_positions", "training_game"):
            t = dict(t, choices=[c for c in t.get("choices") or [] if c.get("id") == "play"])
        out.append(t)
    if (method == "play_out_the_line" and turn_id == ASK
            and not any(t.get("id") == LESSON for t in out)):
        at = next((i for i, t in enumerate(out) if t.get("id") == "s1r"), len(out))
        out[at:at] = _lesson(one)
        # The board now shows the better move and its line, so the words
        # that stood in for it are not said a second time.
        said = better(one)
        if said:
            out = [dict(t, lines=[x for x in t.get("lines") or [] if x != said])
                   if t.get("id") == "s1r" else t for t in out]
    return out


def day_words(played_at: Any, tz: Optional[str] = None, now: Optional[Any] = None) -> Optional[str]:
    """How long ago a game was, in words and in his own day: today, yesterday,
    a few days ago, last week, a while ago. None without a time. No date: a
    date is a number on the page (coordinator, 22 Dec)."""
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo

    from services.progress_two import _when

    played = _when(played_at)
    if not played:
        return None
    try:
        zone = ZoneInfo(tz) if tz else timezone.utc
    except Exception:                                          # noqa: BLE001
        zone = timezone.utc
    now = _when(now) if now is not None else datetime.now(timezone.utc)
    days = (now.astimezone(zone).date() - played.astimezone(zone).date()).days
    if days <= 0:
        return "today"
    if days == 1:
        return "yesterday"
    if days < 7:
        return "a few days ago"
    if days < 14:
        return "last week"
    return "a while ago"


def game_line(one: Mapping[str, Any]) -> str:
    """Which game the talk is about. A game played here against the coach is
    said to be one (coordinator, 14 Dec). When, in words (day_words)."""
    ago = day_words(one.get("played_at"), one.get("tz"))
    whose = "your game with me" if one.get("with_me") else "your game"
    if ago:
        played = "the game you played with me" if one.get("with_me") else "the game you played"
        return f"I have just been through {played} {ago}."
    return f"I have just been through {whose.replace('your game', 'your newest game')}."


def turns_for(one: Mapping[str, Any]) -> Optional[List[Dict[str, Any]]]:
    """What the coach opens with. None when the board cannot be read."""
    after = _after(one)
    san = ((one.get("played") or {}).get("san")) or ""
    if not after or not san:
        return None
    method = method_of(one)
    opening = [{"id": "s0", "kind": "say", "lines": [
        game_line(one),
        OWN_GAME_OPENING if method == "own_game_positions"
        else "One moment in it is worth a minute of yours.",
    ]}]
    if method == "explain_idea":
        # The idea first, then his position (coach memory: explain_idea).
        opening.append({"id": METHOD_IDEA, "kind": "say",
                        "lines": ["Before we look at your game, here is the idea.", habit(one)]})
    return opening + [
        {"id": "s1", "kind": "moment",
         "fen": after["fen"],
         "orientation": "black" if one.get("orientation") == "black" else "white",
         "last_move": after["last_move"],
         "note": one.get("note") or "",
         "href": one.get("href") or None},
        {"id": ASK, "kind": "ask",
         "text": question(one, san),
         "input": "choice",
         "choices": choices_for(one)},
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
    if method_of(one) == "decision_talk":
        # He had a plan: the talk is about the decision (coach memory).
        return f"When you played {san}, what was your plan?"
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


HOME_SQUARES = {chess.WHITE: {chess.B1, chess.G1, chess.C1, chess.F1},
                chess.BLACK: {chess.B8, chess.G8, chess.C8, chess.F8}}
OPENING_MOVES = 15


def _winners_on(board: chess.Board, target: int) -> List[int]:
    """Squares of the side to move whose capture on `target` really wins it,
    cheapest first. Empty unless the piece there is loose (`can_be_won`)."""
    from services.progress_two import can_be_won

    if not can_be_won(board, target):
        return []
    return sorted((sq for sq in board.attackers(board.turn, target) if _wins_it(board, sq, target)),
                  key=lambda sq: WORTH[board.piece_type_at(sq)])


def _loose_before(board: chess.Board) -> List[int]:
    """His pieces their last move left loose: what they could win if it were
    their turn again, before his move. Not read while he is in check."""
    if board.is_check():
        return []
    them_to_move = board.copy(stack=False)
    them_to_move.push(chess.Move.null())
    return [sq for sq in chess.SquareSet(board.occupied_co[board.turn])
            if _winners_on(them_to_move, sq)]


def _read(one: Optional[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    """Everything the answers may rest on, read off the board once.

    aims    what his move did, each a reason he can pick: took, checked, got
            an attacked piece out of danger, protected an attacked piece,
            attacked a loose or bigger piece, brought a piece out.
    threats what the move left, proved: the moved piece can be won, or a
            piece of his their last move attacked is still loose (ignored).
    """
    uci = str(((one or {}).get("played") or {}).get("uci") or "")
    try:
        board = chess.Board(str((one or {}).get("fen")))
        move = chess.Move.from_uci(uci)
    except (ValueError, TypeError):
        return None
    if move not in board.legal_moves:
        return None
    me = board.turn
    mover_type = board.piece_type_at(move.from_square)
    aims: List[Dict[str, str]] = []
    # The checkmate his move set up, if they did nothing (section 17: "I was
    # preparing an attack on f2", offered only when the board proves it).
    from services.said_on_board import mate_threat

    threat_mate = mate_threat(board, move)
    if threat_mate is not None:
        sq = chess.square_name(threat_mate.to_square)
        aims.append({"id": "aim_mate", "label": f"I was setting up checkmate on {sq}",
                     "heard": f"Checkmate on {sq} was a real threat."})
    loose = _loose_before(board)
    before = board.attacks(move.from_square)
    after = board.copy(stack=False)
    after.push(move)
    # A capture that removed the piece attacking one of his is said as that:
    # "protecting" would name the wrong thing (demo, Nxe5 took the pawn on e5
    # that hit the knight on f6).
    saved = None
    if board.is_capture(move) and not board.is_en_passant(move):
        saved = next((sq for sq in loose if sq != move.from_square
                      and move.to_square in board.attackers(not me, sq)
                      and not _winners_on(after, sq)), None)
    if board.is_capture(move):
        taken = chess.PAWN if board.is_en_passant(move) else board.piece_type_at(move.to_square)
        name = chess.piece_name(taken)
        if saved is not None:
            his = chess.piece_name(board.piece_type_at(saved))
            aims.append({"id": "aim_take", "label": f"I was taking the {name} that attacked my {his}",
                         "heard": f"Taking the {name} that attacked your {his} was a fair thing to want."})
        else:
            aims.append({"id": "aim_take", "label": f"I was taking their {name}",
                         "heard": f"Taking their {name} was a fair thing to want."})
    if board.gives_check(move):
        aims.append({"id": "aim_check", "label": "I was giving check",
                     "heard": "A check is always worth looking at."})
    mover = after.piece_at(move.to_square)
    threats: List[Dict[str, Any]] = []
    for sq in loose:
        name = chess.piece_name(board.piece_type_at(sq))
        if sq == move.from_square:
            aims.append({"id": "aim_escape", "label": f"I was moving my {name} out of danger",
                         "heard": f"Getting your {name} out of danger was the right thing to look at."})
            continue
        if after.piece_at(sq) is None or after.piece_at(sq).color != me:
            continue
        # Only their pieces that already attacked it count as "was attacking":
        # a line his own move opened is a different story.
        hits = [h for h in _winners_on(after, sq) if h in board.attackers(not me, sq)] \
            if _winners_on(after, sq) else []
        if not hits and _winners_on(after, sq):
            continue
        if not hits and sq == saved:
            continue
        if not hits:
            aims.append({"id": "aim_defend",
                         "label": f"I was protecting my {name} on {chess.square_name(sq)}",
                         "heard": f"Looking after your {name} was right."})
        else:
            theirs = chess.piece_name(after.piece_type_at(hits[0]))
            threats.append({"id": "missed_threat",
                            "label": f"I did not see their {theirs} was attacking my {name}",
                            "from": chess.square_name(hits[0]), "to": chess.square_name(sq),
                            "theirs": theirs, "his": name,
                            "winners": [{"from": chess.square_name(h), "to": chess.square_name(sq),
                                         "theirs": chess.piece_name(after.piece_type_at(h))}
                                        for h in hits]})
    if not after.is_check() and not after.is_pinned(me, move.to_square):
        targets = []
        for sq in after.attacks(move.to_square):
            piece = after.piece_at(sq)
            if (piece is None or piece.color == me or piece.piece_type == chess.KING
                    or sq in before or sq == move.to_square):
                continue
            if not after.attackers(not me, sq) or WORTH[piece.piece_type] > WORTH[mover.piece_type]:
                targets.append((WORTH[piece.piece_type], sq, piece.piece_type))
        if targets:
            _worth, sq, kind = max(targets)
            name = chess.piece_name(kind)
            aims.append({"id": "aim_attack",
                         "label": f"I wanted to attack their {name} on {chess.square_name(sq)}",
                         "heard": f"Going after their {name} was a fair idea."})
    if (mover_type in (chess.KNIGHT, chess.BISHOP) and move.from_square in HOME_SQUARES[me]
            and board.fullmove_number <= OPENING_MOVES):
        name = chess.piece_name(mover_type)
        aims.append({"id": "aim_develop", "label": f"I was bringing my {name} out",
                     "heard": "Bringing your pieces out is the right thing to want."})
    return {"aims": aims, "threats": threats}


def _aims(one: Optional[Mapping[str, Any]]) -> List[Dict[str, str]]:
    return (_read(one) or {}).get("aims") or []


def _ignored(one: Optional[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    """The piece of his their last move attacked and his move left loose."""
    threats = (_read(one) or {}).get("threats") or []
    return threats[0] if threats else None


def choices_for(one: Optional[Mapping[str, Any]]) -> List[Dict[str, str]]:
    """The answers to the first question, built from this board (section 22).

    Up to three, each true of the position: the first thing his move did, the
    first proved danger it left, then whichever of these the board supports
    (a second reason, "I saw it", their earlier threat, the better move he
    may have weighed). Always "I am not sure"; the page always shows the box
    for his own words. The plain three only when nothing is proved, and that
    is logged.
    """
    read = _read(one) or {"aims": [], "threats": []}
    aims = read["aims"]
    mate = (one or {}).get("mate") or None
    them = None if mate else taker(one)
    dangers: List[Dict[str, str]] = []
    if mate:
        dangers.append({"id": "missed", "label": "I did not look at their checks"})
    elif them:
        dangers.append({"id": "missed", "label": f"I did not see my {them['his']} could be taken"})
    dangers += [{"id": t["id"], "label": t["label"]} for t in read["threats"][:1]]
    extra: List[Dict[str, str]] = []
    if them:
        extra.append({"id": "saw", "label": "I saw it could be taken, but went ahead"})
    reason = (one or {}).get("reason") or None
    san = ((one or {}).get("played") or {}).get("san") or ""
    if reason and reason.get("best_san") and not mate:
        extra.append({"id": "considered", "label": f"I thought about {reason['best_san']}, but chose {san}"})
    if not aims and not dangers and not extra:
        logger.info("home_two_student: no board answers for %s:%s, plain set used",
                    (one or {}).get("game_id"), (one or {}).get("ply"))
        return [dict(c) for c in CHOICES]
    plain = [{"id": a["id"], "label": a["label"]} for a in aims]
    if plain and not mate and method_of(one) == "decision_talk":
        # "What was your plan?" is answered with plans this move could have
        # had, each true of the board (coach memory: decision_talk).
        return plain[:3] + [dict(CHOICES[2])]
    out = plain[:1] + dangers[:1]
    for more in plain[1:2] + extra + dangers[1:]:
        if len(out) >= 3:
            break
        out.append(more)
    if len(out) < 2:
        out.append(dict(CHOICES[1] if plain else CHOICES[0]))
    out.append(dict(CHOICES[2]))
    return out


def _label(choice: str, one: Optional[Mapping[str, Any]] = None) -> str:
    if (one or {}).get("praise"):
        from services.praise_talk import CHOICES as PRAISE_CHOICES
        return next((c["label"] for c in PRAISE_CHOICES if c["id"] == choice), "")
    for known in (choices_for(one) if one else []) + CHOICES + [MISJUDGED] + list(CLOCK_CHOICES.values()):
        if known["id"] == choice:
            return known["label"]
    return ""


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

    In order: the mate his move allowed; a piece their last move attacked
    that his move left to be won (when the piece he moved is safe); the reason
    the review card proved for this move (services/moment_reason); the
    detector's label, except a label that names a tactic the board has not
    shown. One rule, the one the board proves (tester, 14 Dec: the reply gave
    "look at what their last move went after" and "can anything take it where
    it is going?" together, about a piece he had not moved)."""
    if (one or {}).get("praise") and one.get("habit"):
        return one["habit"]          # a praise talk names its own rule (praise_talk)
    mate = (one or {}).get("mate") or None
    if mate:
        return BACK_RANK_TEACH if mate.get("back_rank") else MATE_TEACH
    if not taker(one) and _ignored(one):
        return TEACH["opponent_threats"]
    reason = (one or {}).get("reason") or None
    if reason and reason.get("habit"):
        return reason["habit"]
    pattern = str((one or {}).get("pattern") or "")
    if pattern in NEEDS_PROOF:
        return GENERAL_TEACH
    return TEACH.get(pattern, GENERAL_TEACH)


def better(one: Optional[Mapping[str, Any]]) -> str:
    """The better move with what it does, for the replies whose board
    already shows something else (their capture). Empty when nothing is
    proved for this move, and empty when what the better move does is not
    proved: never a bare "h3 was better." (22 Dec, Mohit's Be6+: the move was
    named and nothing said why; the habit says the why instead)."""
    from services.moment_reason import better_sentence

    reason = (one or {}).get("reason") or None
    if not reason or (one or {}).get("mate"):
        return ""
    # No bare list of moves after it (the 2 Oct rule): the lesson board plays the line.
    return better_sentence(san=str(reason.get("best_san") or ""),
                           words=str(reason.get("better_words") or ""),
                           why=str(reason.get("better_why") or ""))


def gives_why(turns: Sequence[Mapping[str, Any]], rule: str) -> bool:
    """The reply already says why, other than the habit: the lesson board (the
    better move with its proved sentence) or a better move said with what it
    does. Their capture shown on the board is what happened, not a why."""
    for t in turns:
        if t.get("id") == LESSON:
            return True
        if t.get("id") == "s1r" and any(
                x and x != rule and " was better" in x for x in t.get("lines") or []):
            return True
    return False


def _lesson(one: Optional[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """After he answers: the better move on the board and the line, when the
    review card's prover stands behind a reason for this move."""
    from services.moment_reason import lesson_board

    if not one or one.get("mate"):
        return []
    shown = lesson_board(one, LESSON)
    if not shown:
        return []
    their = str(((one.get("reason") or {}).get("their_said")) or "")
    if their:
        # Their answer, then the better move with what it does, or this talk's
        # one rule when nothing about the better move is proved (22 Dec).
        shown = dict(shown, note=f"{their} {better(one) or habit(one)}")
    return [shown]


# Every lesson Home 2 can teach, under the short key its "Play a game" link
# carries, and the name the game shows it under ("Today we're working on
# ..."). The words are the constants above and in moment_reason, never a
# copy: the game takes them from here (tester, 14 Dec: Home 2 taught one
# thing and the game it opened worked on another).
def _lesson_list() -> List[tuple]:
    from services import moment_reason as mr

    return [
        ("piece", mr.PIECE_HABIT, "Keeping each piece safe where it lands"),
        ("their_checks", mr.CHECK_HABIT, "The checks your opponent can give next"),
        ("captures", mr.CAPTURE_HABIT, "The captures you have"),
        ("your_checks", mr.OWN_CHECK_HABIT, "The checks you can give"),
        ("threats", mr.THREAT_HABIT, "Moves that threaten something of theirs"),
        ("mate", MATE_TEACH, "The checks your opponent can give next"),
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


def _taker_board(one: Optional[Mapping[str, Any]], them: Mapping[str, Any]) -> Dict[str, Any]:
    """The position with their piece's capture drawn on it."""
    return {"id": BOARD, "kind": "moment", "replaces": "s1",
            "fen": them["fen"], "orientation": them["orientation"],
            "last_move": them["last_move"],
            "arrows": [[them["from"], them["to"], "red"]],
            "note": f"Their {them['theirs']} on {them['from']} can take it.",
            "href": (one or {}).get("href") or None}


def threat_target(one: Optional[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    """The piece of his the board question asks about: the one his move left
    loose, else the one their last move attacked and his move left loose.
    Same keys as `taker`, plus every piece of theirs that wins it."""
    them = taker(one)
    if them:
        return {**them, "winners": winners(one), "own_move": True}
    threat = _ignored(one)
    found = _position(one or {})
    after = _after(one or {})
    if not threat or not found or not after:
        return None
    board, _played = found
    return {"from": threat["from"], "to": threat["to"], "theirs": threat["theirs"],
            "his": threat["his"], "winners": threat["winners"], "own_move": False,
            "fen": after["fen"], "last_move": after["last_move"],
            "orientation": "black" if (one or {}).get("orientation") == "black" else "white",
            "side_to_move": "black" if board.turn == chess.BLACK else "white"}


def _taken_after(one: Optional[Mapping[str, Any]], target: Mapping[str, Any],
                 hit: Mapping[str, str]) -> Optional[Dict[str, Any]]:
    """The board with the capture he found played on it, for either target."""
    if target.get("own_move"):
        return taken_board(one, hit)
    found = _position(one or {})
    if not found:
        return None
    board, _played = found
    try:
        move = chess.Move(chess.parse_square(hit["from"]), chess.parse_square(hit["to"]))
    except (ValueError, KeyError, TypeError):
        return None
    if move not in board.legal_moves:
        return None
    board.push(move)
    return {"id": TAKEN, "kind": "moment", "replaces": "s1", "fen": board.fen(),
            "orientation": target["orientation"], "last_move": [hit["from"], hit["to"]]}


def _ignored_board(one: Optional[Mapping[str, Any]], threat: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The position after his move with their capture of the piece he left."""
    after = _after(one or {})
    if not after:
        return None
    return {"id": BOARD, "kind": "moment", "replaces": "s1",
            "fen": after["fen"],
            "orientation": "black" if (one or {}).get("orientation") == "black" else "white",
            "last_move": after["last_move"],
            "arrows": [[threat["from"], threat["to"], "red"]],
            "note": f"Their {threat['theirs']} on {threat['from']} can take your {threat['his']}.",
            "href": (one or {}).get("href") or None}


def misjudged_end(one: Optional[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """The end of the talk for "I saw it, but judged it wrong", with no
    further question: heard, the better move and its line, then a game."""
    return ([{"id": "s1h", "kind": "say", "lines": [HEARD["saw_misjudged"]]}]
            + _lesson(one)
            + _then_a_game(["Before you move, play the line out in your head to the end.",
                            habit(one)], one))


def reply_turns(one: Optional[Mapping[str, Any]], choice: str, said: str) -> List[Dict[str, Any]]:
    """The answer to what he actually said.

    Four answers, four replies (ad, 10 Dec). The two that look at the board
    need the board to show one thing -- which of their pieces could take his
    -- so when it cannot, they fall back to what the coach said before. The
    reply is never longer than one extra step, and the step always ends at a
    game.
    """
    them = taker(one)
    mine = _you(ASK, said or _label(choice, one) or "I am not sure")

    if said:
        # His own words, read on the board: what they claim is checked and
        # said back, then what they could do (sections 16-18).
        return read_said(one, said, ASK)

    if choice == "plan":
        # A plan is a thing to ask about, not to correct.
        return [mine,
                {"id": "s1h", "kind": "say", "lines": [HEARD["plan"]]},
                {"id": WONDER, "kind": "ask", "text": WONDERED,
                 "input": "choice", "choices": []}]

    mate = (one or {}).get("mate") or None
    aim = next((a for a in _aims(one) if a["id"] == choice), None)
    if aim:
        # He says what he was doing, and the board shows it was true. That is
        # heard as a fair aim, then what it left behind (section 23: he was on
        # his own idea and the threat went unseen, so the threat is shown).
        heard = {"id": "s1h", "kind": "say", "lines": [aim["heard"], "But look at what it left."]}
        shown = _mate_board(one) if mate else None
        if shown:
            return [mine, heard, shown] + _then_a_game([habit(one)], one)
        if them:
            return [mine, heard, _taker_board(one, them)] + _then_a_game([better(one), habit(one)], one)
        ignored = _ignored(one)
        shown = _ignored_board(one, ignored) if ignored else None
        if shown:
            return [mine, heard, shown] + _then_a_game([better(one), habit(one)], one)
        return ([mine, {"id": "s1h", "kind": "say", "lines": [aim["heard"]]}]
                + _lesson(one) + _then_a_game([habit(one)], one))

    ignored = _ignored(one)
    shown = _ignored_board(one, ignored) if ignored else None
    if choice == "missed_threat" and shown:
        # Their last move had already made the threat; his move did not answer
        # it (section 23, threat awareness): the threat is shown on the board.
        return [mine,
                {"id": "s1h", "kind": "say", "lines": [HEARD["missed"]]},
                shown] + _then_a_game([better(one), habit(one)], one)

    reason = (one or {}).get("reason") or None
    if choice == "considered" and reason and reason.get("best_san"):
        # He had the better move in view: so the choice between the two is
        # what to look at, not the seeing (section 23, a fair alternative).
        return ([mine, {"id": "s1h", "kind": "say", "lines": [
                    f"Then you were close. {reason['best_san']} was the one to choose."]}]
                + _lesson(one)
                + _then_a_game(["When two moves look good, check what each one leaves loose.",
                                habit(one)], one))

    if choice == "saw_misjudged" and not them:
        # He saw it and judged it wrong, and no piece of his can be pointed
        # at: the better move and its line, then working it out before moving.
        return [mine] + misjudged_end(one)

    if choice in ("saw", "saw_misjudged") and them:
        # He saw it and went ahead: that is a sum he did, so it is asked about
        # rather than corrected (section 23, calculation).
        return [mine,
                {"id": "s1h", "kind": "say", "lines": ["Then it came down to what happens next."]},
                _taker_board(one, them),
                {"id": AGAIN, "kind": "ask", "text": SAW_ASK.format(theirs=them["theirs"]),
                 "input": "choice", "choices": []}]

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
        # What he said is said back first, with the pieces the board names.
        return [mine,
                {"id": "s1h", "kind": "say", "lines": [missed_heard(them)]},
                _taker_board(one, them)] + _then_a_game([better(one), habit(one)], one)

    look = threat_target(one) if choice == "unsure" else None
    if look:
        # Not sure is a place to look, not a place to be told. One small
        # question about this board, answered on the board: the piece his move
        # left, or the one their last move went after and he left there.
        return [mine,
                {"id": "s1h", "kind": "say", "lines": [HEARD["unsure"]]},
                {"id": BOARD, "kind": "moment", "replaces": "s1",
                 "fen": look["fen"], "orientation": look["orientation"],
                 "last_move": look["last_move"],
                 "side_to_move": look["side_to_move"],
                 "note": f"Your {look['his']} is on {look['to']}.",
                 "input": "move"},
                {"id": BOARD_ASK, "kind": "ask", "text": SHOW_ME,
                 "input": "move", "move_prompt": PLAY_IT}]

    # No piece of his to point at: the better move and its line, when the
    # card proved one, then the habit.
    return [mine] + _lesson(one) + _then_a_game([HEARD.get(choice, HEARD["unsure"]), habit(one)], one)


# --------------------------------------------------------------------------
# His own words, read on the board (sections 16-18)
# --------------------------------------------------------------------------
_TRUE_WORDS = {
    "aim_mate": "You are right. If they did nothing, {mate_san} would be checkmate.",
    "aim_move": "If they did nothing: {words}",
    "aim_attack": "Yes. Your {piece} on {on} does attack {square}.",
    "aim_take": "Yes. If they did nothing: {words}",
    "aim_defend": "Yes. Your {piece} on {on} does protect {square}.",
    "aim_fork": "{words}",
}
_FALSE_WORDS = {
    "aim_attack_not": "Your {piece} on {on} does not reach {square} from there.",
    "aim_take_not": "From there you could not take on {square} next move.",
    "aim_defend_not": "Your {piece} on {on} does not protect {square}.",
    "aim_check_not": "From there you had no new check next move.",
    "aim_move_not": "{said_move} is not possible there.",
    "aim_fork_not": "{words}",
}


def _said_line(code: str, c: Mapping[str, Any]) -> Optional[str]:
    """What the coach says back to a claim the board settled."""
    if code == "aim_take" and c.get("now"):
        return f"Yes. {c['words']}"
    if code == "aim_check":
        return (f"Yes, {c['san']} was check." if c.get("now")
                else f"Yes. If they did nothing, you had {c['check_san']}.")
    if code == "aim_mate_not":
        where = f" on {c['square']}" if c.get("square") else ""
        return f"I looked. Even if they did nothing, there was no checkmate{where} in one move."
    text = _TRUE_WORDS.get(code) or _FALSE_WORDS.get(code)
    try:
        return text.format(**c) if text else None
    except (KeyError, IndexError):
        return None


def _their_turn(one: Optional[Mapping[str, Any]], lines: Sequence[str],
                say_id: str = "s1h") -> List[Dict[str, Any]]:
    """After his idea is settled: what THEY could do, on the board (section
    16: was the attack sound, did they have an important reply?). The same
    board question and grading the talk already has (threat_target,
    after_the_second_question), else the mate they had, else the better move
    and the habit."""
    lines = [x for x in lines if x]
    mate = (one or {}).get("mate") or None
    shown = _mate_board(one) if mate else None
    if shown:
        return ([{"id": say_id, "kind": "say", "lines": lines + ["But it was their move first, and they had checkmate."]},
                 shown] + _then_a_game([habit(one)], one))
    look = threat_target(one)
    if look:
        return [{"id": say_id, "kind": "say", "lines": lines + ["But it was their move first."]},
                {"id": BOARD, "kind": "moment", "replaces": "s1",
                 "fen": look["fen"], "orientation": look["orientation"],
                 "last_move": look["last_move"], "side_to_move": look["side_to_move"],
                 "note": f"Your {look['his']} is on {look['to']}.", "input": "move"},
                {"id": BOARD_ASK, "kind": "ask", "text": SHOW_ME,
                 "input": "move", "move_prompt": PLAY_IT}]
    return ([{"id": say_id, "kind": "say", "lines": lines}] + _lesson(one)
            + _then_a_game([better(one), habit(one)], one))


def _his_next_board(one: Optional[Mapping[str, Any]]):
    """The position after his move, his turn again ("if they did nothing")."""
    from services.said_on_board import his_next

    found = _position(one or {})
    return his_next(found[0]) if found else None


def _clock_choices(one: Optional[Mapping[str, Any]]) -> List[Dict[str, str]]:
    """The clock answers this move's stored clock supports, at most one."""
    clock = (one or {}).get("clock") or {}
    flag = clock.get("flag")
    if flag in CLOCK_CHOICES:
        return [dict(CLOCK_CHOICES[flag])]
    left = clock.get("left")
    if isinstance(left, (int, float)) and left < LOW_CLOCK_SECONDS:
        return [dict(CLOCK_CHOICES["time_pressure_blunder"])]
    return []


def clock_backs_time(clock: Optional[Mapping[str, Any]]) -> Optional[bool]:
    """Does this move's stored clock back "I had no time"? True: little time
    left (LOW_CLOCK_SECONDS) or a fast/low-time flag; False: the clock shows
    time left; None: no clock record, nothing to check. The same line
    _clock_choices draws, so the talk and the objectives agree
    (objective_reading.read_explanation reads it too)."""
    clock = clock or {}
    if clock.get("flag") in ("time_pressure_blunder", "snap_decision"):
        return True
    left = clock.get("left")
    if isinstance(left, (int, float)):
        return left < LOW_CLOCK_SECONDS
    return None


# His clock said otherwise (S11 journey, 17 Dec: "I had 40 seconds" with a
# lot of time on the clock). Said gently; no number, no blame.
CLOCK_SAYS_OTHERWISE = "Your clock still had time left on this move, so it may not have been the clock."
# Choices that say he did not see it: never offered after "I saw it".
DID_NOT_SEE_IDS = ("missed", "missed_threat")


def follow_up(one: Optional[Mapping[str, Any]], code: str, said: str = "") -> Dict[str, Any]:
    """ONE question in words when his words name nothing the board can check
    (coordinator, 14 Dec): choices from what is known -- his clock on that
    move, then the answers this board supports. Never asks him to show a
    feeling on the board.

    `said`: his words. After "I saw it" no choice says he did not see it; when
    he names the clock and the move's clock had time left, the question says
    so first instead of taking his word over the record."""
    from services.objective_reading import said_he_saw

    clock = _clock_choices(one)
    saw = said_he_saw(said)
    board = [c for c in choices_for(one) if c["id"] != "unsure"
             and not (saw and c["id"] in DID_NOT_SEE_IDS)]
    picked = (clock + board)[:3]
    if not any(c["id"] in _SAW_IT_IDS for c in picked):
        # Always a way to say "I saw it, but judged it wrong".
        picked = picked[:2] + [dict(MISJUDGED)]
    choices = picked + [dict(CHOICES[2])]
    if code == "time" and clock:
        text = FOLLOW_CLOCK_ASK
    elif code == "time" and clock_backs_time((one or {}).get("clock")) is False:
        text = f"{CLOCK_SAYS_OTHERWISE} {FOLLOW_ASK}"
    else:
        text = FOLLOW_ASK
    return {"id": FOLLOW, "kind": "ask", "text": text, "input": "choice", "choices": choices}


def read_said(one: Optional[Mapping[str, Any]], said: str, turn_id: str,
              last: bool = False) -> List[Dict[str, Any]]:
    """The reply to his own words. `last`: this was already a second question,
    so nothing more is asked in words; what cannot be checked is kept."""
    from services.objective_reading import said_misjudged
    from services.said_on_board import claim

    if said_misjudged(said):
        # "I saw it but worked it out wrong": the same answer as the tap, so
        # it is heard the same way and read as a sum got wrong (9G-R148 gate).
        mine = _you(turn_id, said)
        mine["read"] = MISJUDGED["id"]
        if last:
            return [mine] + misjudged_end(one)
        return [mine] + reply_turns(one, MISJUDGED["id"], "")[1:]

    c = claim(str((one or {}).get("fen") or ""),
              str(((one or {}).get("played") or {}).get("uci") or ""), said)
    code = c.get("code") or "unread"
    mine = _you(turn_id, said)
    mine["read"] = code
    line = _said_line(code, c)

    if code in _TRUE_WORDS or code == "aim_check":
        return [mine] + _their_turn(one, [line])

    if code in _FALSE_WORDS or code == "aim_mate_not":
        nxt = _his_next_board(one)
        if nxt is not None and not last:
            # Wrong about the board, so he shows what he meant instead.
            return [mine,
                    {"id": "s1h", "kind": "say", "lines": [line]},
                    {"id": SHOW, "kind": "moment", "replaces": "s1", "fen": nxt.fen(),
                     "orientation": "black" if (one or {}).get("orientation") == "black" else "white",
                     "side_to_move": "white" if nxt.turn == chess.WHITE else "black",
                     "note": "If they did nothing: your move.", "input": "move"},
                    {"id": SHOW_ASK, "kind": "ask", "text": SHOW_IT, "input": "move",
                     "move_prompt": "Play it on the board."}]
        return [mine] + _their_turn(one, [line])

    if code == "considered":
        reason = (one or {}).get("reason") or {}
        if reason.get("best_san") == c.get("said_move"):
            return [mine] + reply_turns(one, "considered", "")[1:]
        return [mine] + _their_turn(one, [f"So you were choosing between {c['said_move']} and {c['san']}."])

    if code in ("missed", "unsure"):
        return [mine] + reply_turns(one, code, "")[1:]

    # Nothing a board can check ("I felt rushed"): one question in words,
    # then whatever he says is kept and the talk moves on.
    if last:
        return ([mine, {"id": "s1h4", "kind": "say", "lines": [KEPT]}]
                + _lesson(one) + _then_a_game([habit(one)], one))
    return [mine, follow_up(one, code, said)]


def _after_their_capture(one: Optional[Mapping[str, Any]], said: str) -> Optional[str]:
    """A move he names, read on the board after their piece took his."""
    from services.said_on_board import describe, parse, words

    them = taker(one)
    shown = taken_board(one, them) if them else None
    if not shown:
        return None
    board = chess.Board(shown["fen"])
    for token in words(said)["moves"]:
        move = parse(board, token)
        if move is not None:
            return f"After their {them['theirs']} took it: {describe(board, move)}"
    return None


def _show_answer(one: Optional[Mapping[str, Any]],
                 payload: Mapping[str, Any]) -> Optional[List[Dict[str, Any]]]:
    """The move he had in mind, played on the board: what it does, from the
    board, then what they could do."""
    from services.said_on_board import describe

    nxt = _his_next_board(one)
    played = str(payload.get("move") or "")
    if nxt is None or len(played) < 4:
        return None
    try:
        move = chess.Move.from_uci(played[:5])
    except ValueError:
        return None
    if move not in nxt.legal_moves and len(played) == 4:
        move = chess.Move.from_uci(played + "q")   # a pawn reaching the end
    if move not in nxt.legal_moves:
        return None
    san = str(payload.get("move_san") or "").strip() or nxt.san(move)
    mine = _you(SHOW_ASK, san)
    return [mine] + _their_turn(one, [f"If they did nothing: {describe(nxt, move)}"], say_id="s1h3")


def after_the_second_question(one: Optional[Mapping[str, Any]],
                              turn_id: str,
                              payload: Mapping[str, Any]) -> Optional[List[Dict[str, Any]]]:
    """The end of the talk, once the extra step has been answered."""
    if turn_id == WONDER:
        said = str(payload.get("said") or "").strip()
        if not said:
            return None
        # About his own move again, so read the same way; no third question.
        return read_said(one, said, WONDER, last=True)

    if turn_id == AGAIN:
        said = str(payload.get("said") or "").strip()
        if not said:
            return None
        # "What did you expect after their knight took it?": a move he names
        # is read on THAT board, after their capture, never "if they did
        # nothing". Before 14 Dec this was also the plan question; a talk
        # saved then replays here and gets the same reply it got.
        seen = _after_their_capture(one, said)
        if seen:
            return [_you(AGAIN, said)] + _lesson(one) + _then_a_game([seen, better(one), habit(one)], one)
        return [_you(AGAIN, said)] + _lesson(one) + _then_a_game([HEARD_TYPED, habit(one)], one)

    if turn_id == FOLLOW:
        said = str(payload.get("said") or "").strip()
        if said:
            return read_said(one, said, FOLLOW, last=True)
        choice = str(payload.get("choice") or "")
        if choice in CLOCK_HEARD:
            mine = _you(FOLLOW, _label(choice, one) or choice)
            mine["read"] = choice
            return ([mine, {"id": "s1h4", "kind": "say", "lines": [CLOCK_HEARD[choice]]}]
                    + _lesson(one) + _then_a_game([habit(one)], one))
        if not choice:
            return None
        if choice == MISJUDGED["id"]:
            # Already the second question: no third one.
            mine = _you(FOLLOW, MISJUDGED["label"])
            mine["read"] = choice
            return [mine] + misjudged_end(one)
        rest = reply_turns(one, choice, "")
        return [_you(FOLLOW, _label(choice, one) or choice)] + rest[1:]

    if turn_id in (SHOW, SHOW_ASK):
        return _show_answer(one, payload)

    mate = (one or {}).get("mate") or None
    if turn_id in (BOARD, BOARD_ASK) and mate and mate.get("in_one"):
        return _mate_answer(one, mate, payload)

    if turn_id in (BOARD, BOARD_ASK):
        them = threat_target(one)
        played = str(payload.get("move") or "")
        san = str(payload.get("move_san") or "").strip()
        if not them or len(played) < 4:
            return None
        # Any of them that really wins it is right, not only the one the
        # coach would have named. "Not that one" is for a piece that cannot
        # take it, or that loses by taking it (ad, 10 Dec).
        hit = next((w for w in them["winners"]
                    if played[:2] == w["from"] and played[2:4] == w["to"]), None)
        found = (f"Yes, their {hit['theirs']} can take it." if hit else
                 f"Not that one. It is their {them['theirs']} on {them['from']}.")
        shown = _taken_after(one, them, hit) if hit else None
        return ([_you(BOARD_ASK, san or played)] + ([shown] if shown else [])
                + _then_a_game([found, better(one), habit(one)], one))

    return None


def _lesson_of_topic(topic_key: Any) -> Optional[Dict[str, Any]]:
    """The lesson a practice game carries for this topic, when there is one."""
    key = PIECE_LESSON if topic_key == "piece_safety" else topic_key
    return lesson_for(key)


def day_talk(pick: Mapping[str, Any], steps: Sequence[Mapping[str, Any]],
             with_button: bool = True) -> Optional[Dict[str, Any]]:
    """The coach's line on a day with no move to talk about: one sentence
    naming today's step and one button to it. `with_button=False` where the
    step is already the lead card on the same page (Home 3), so one step does
    not get two Start buttons. Built from the pick and today's
    own steps, nothing else: the new idea's name is the NEW step's title, the
    look back is the LOOK BACK step's, the waiting practice is its lesson.
    When today has no step for the pick, the next one that is there: a
    look back, then something new, then today's first step. Home is never
    silent (coordinator, 14 Dec). None only when today has no step at all.
    """
    for kind in dict.fromkeys([pick.get("pick"), "look_back", "teach_new"]):
        said = _day_line(pick, kind, steps, with_button)
        if said:
            return said
    first = next((s for s in steps or [] if s.get("url") and s.get("title")), None)
    if not first:
        return None
    title = str(first["title"]).rstrip(".")
    turns = [{"id": "d0", "kind": "say",
              "lines": [f"Today, let us start here: {title[:1].lower() + title[1:]}."]}]
    if with_button:
        turns.append({"id": "d1", "kind": "ask", "text": "", "input": "go",
                      "choices": [{"id": "go", "label": "Start", "href": first["url"]}]})
    return {"id": "day:first_step", "mine": False, "day": True, "pick": "first_step",
            "topic_key": pick.get("topic_key"), "slot": first.get("slot"), "turns": turns}


def look_back_name(title: Any) -> str:
    """What a look back row is about, without the row's own "Look back: ... ."
    wrapper (daily_plan names every look back "Look back: <name>."). The day
    talk said "let us look back at Look back: fork., to check..." (9G item 10)."""
    name = str(title or "").strip()
    if name.lower().startswith("look back:"):
        name = name[len("look back:"):].strip()
    return name.rstrip(".").strip() or "it"


def _day_line(pick: Mapping[str, Any], kind: Any, steps: Sequence[Mapping[str, Any]],
              with_button: bool) -> Optional[Dict[str, Any]]:
    by_slot = {s.get("slot"): s for s in steps or [] if s.get("slot")}
    seen = pick.get("evidence") or {}
    line = label = href = None
    reading = int(seen.get("still_being_read") or 0) > 0 and not int(seen.get("new_games") or 0)
    if kind == "teach_new" and reading:
        # Games in the queue and none read yet: say so, and claim nothing
        # about them (coach memory's new-student case E).
        step = by_slot.get("new") or {}
        line = "I am still reading your games. I will tell you what I see once I have been through them."
        if step.get("url"):
            line += f" Until then, here is something new: {step['title']}."
            label, href = "Start", step["url"]
    elif kind == "teach_new" and by_slot.get("new", {}).get("url"):
        step = by_slot["new"]
        line, label, href = (f"Today I would like to show you something new: {step['title']}.",
                             "Start", step["url"])
    elif kind == "look_back" and by_slot.get("look_back", {}).get("url"):
        step = by_slot["look_back"]
        line, label, href = (f"Today, let us look back at {look_back_name(step['title'])}, to check it has stuck.",
                             "Look back", step["url"])
    elif kind == "practice_waiting":
        lesson = _lesson_of_topic(pick.get("topic_key"))
        if lesson:
            what = lesson["label"][:1].lower() + lesson["label"][1:]
            line, label, href = (f"Your practice game on {what} is still waiting for you.",
                                 "Play it", f"/play-with-coach-2?lesson={lesson['key']}")
        elif by_slot.get("play", {}).get("url"):
            line, label, href = ("Your practice game is still waiting for you.",
                                 "Play it", by_slot["play"]["url"])
    if not line:
        return None
    turns = [{"id": "d0", "kind": "say", "lines": [line]}]
    if href and with_button:
        turns.append({"id": "d1", "kind": "ask", "text": "", "input": "go",
                      "choices": [{"id": "go", "label": label, "href": href}]})
    return {"id": f"day:{kind}", "mine": False, "day": True, "pick": kind,
            "topic_key": pick.get("topic_key"), "slot": next(
                (s for s, k in (("new", "teach_new"), ("look_back", "look_back"),
                                ("play", "practice_waiting")) if k == kind), None),
            "turns": turns}


def conversation_id(one: Mapping[str, Any]) -> str:
    """"mine:<game_id>:<ply>": one talk per move, whatever the day. The
    coach-memory read never picks a move already discussed, and "unfinished"
    picks this same id again so the talk carries on (coaching_relationship
    parses it: home_move_of)."""
    return ":".join([MINE, str(one.get("game_id") or ""), str(one.get("ply"))])


def is_mine(conversation_id_value: Any) -> bool:
    return str(conversation_id_value or "").startswith(MINE + ":")


def _said_of(conversation_id_value: Any) -> tuple:
    bits = str(conversation_id_value or "").split(":")
    return (bits[1] if len(bits) > 1 else "", bits[2] if len(bits) > 2 else "")


# How many moments are read to find one move again. The coach-memory read
# picks from six (coaching_relationship.next_conversation, most=6).
MOMENTS_LOOKED_AT = 12


async def moment_at(db: Any, user_id: str, game_id: Any, ply: Any) -> Optional[Dict[str, Any]]:
    """The full moment for one move, read the two ways a move gets picked: by
    the objective's topic (as the coach-memory read picks it), then newest
    game first. None when neither still names that move."""
    from services import progress_two

    topic = ""
    try:
        from services.coaching_objective import active_objective
        topic = str(((await active_objective(db, user_id)) or {}).get("topic_key") or "")
    except Exception as exc:                                   # noqa: BLE001
        logger.debug("home_two_student: objective unread (%s)", exc)
    for how in ({"topic": topic, "order": "topic"}, {"order": "age"}):
        for found in await progress_two.read_moments(db, user_id, most=MOMENTS_LOOKED_AT,
                                                     with_coach_games=True, **how):
            if str(found.get("game_id")) == str(game_id) and str(found.get("ply")) == str(ply):
                return found
    return None


# Picks whose talk is about the miss in `also`: their `moment` is a good move
# (coach memory, 14 Dec). A good decision has its own talk now (praise_talk).
TALK_ABOUT_ALSO = ("follow_up_applied",)
# Picks with no move at all: the talk names today's step instead (day_talk).
DAY_PICKS = ("teach_new", "look_back", "practice_waiting")


def _no_move(nxt: Mapping[str, Any]) -> Dict[str, Any]:
    """The pick for a day with no move to talk about, for `day_talk`. A pick
    that named a move the page could not show falls back to its look back."""
    pick = nxt.get("pick") if nxt.get("pick") in DAY_PICKS else "look_back"
    return {"day": True, "pick": pick, "topic_key": (nxt.get("topic") or {}).get("key"),
            "evidence": nxt.get("evidence") or {}}


async def _picked(db: Any, user_id: str, write: bool = True,
                  tz: Optional[str] = None) -> tuple:
    """The moment the coach-memory read chose, and the read itself.

    `next_conversation` returns facts: which move, never words. No moment
    (look back, teach new, practice waiting) means no move talk: no moment is
    made up, and `day_talk` names today's step instead. `write=False` when an
    admin is viewing as the student: the read then records nothing.
    """
    from services import coaching_relationship as cr

    # The same time zone the day card uses, so "today" is the same day.
    nxt = await cr.next_conversation(db, user_id, write=write, tz_name=tz)
    move = nxt.get("moment") or None
    if nxt.get("pick") in TALK_ABOUT_ALSO:
        move = nxt.get("also") or None
    if not move:
        return None, nxt
    if move.get("fen") and move.get("played"):
        return move, nxt
    if move.get("game_id") and move.get("ply") is not None:
        from services.praise_talk import good_move_at
        if nxt.get("pick") == "good_decision":
            return await good_move_at(db, user_id, move["game_id"], move["ply"]), nxt
        found = await moment_at(db, user_id, move["game_id"], move["ply"])
        if found is None and nxt.get("pick") == "unfinished":
            # An unanswered praise talk carries on too: its move is a good one.
            found = await good_move_at(db, user_id, move["game_id"], move["ply"])
        return found, nxt
    return None, nxt


async def talk(db: Any, user_id: str, write: bool = True,
               with_day: bool = False, tz: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """His own talk, or None when his games do not give one.

    `with_day`: on a day with no move to talk about, return the pick itself
    ({"day": True, "pick", "topic_key"}) so a page holding today's steps can
    turn it into a talk with `day_talk`. Home 2 has no steps, so it keeps None.
    """
    try:
        one, nxt = await _picked(db, user_id, write=write, tz=tz)
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("home_two_student: no moment for %s (%s)", user_id, str(exc)[:160])
        return None
    if not one:
        wanted = nxt.get("also") if nxt.get("pick") in TALK_ABOUT_ALSO else nxt.get("moment")
        if wanted:
            # The read picked a move this page cannot find (tester, 14 Dec: a
            # move from a game with the coach). Say so in the log; the page
            # names today's step rather than go silent.
            logger.warning("home_two_student: picked move not found for %s (%s)",
                           user_id, nxt.get("pick"))
        elif nxt.get("pick") in TALK_ABOUT_ALSO:
            # Good news with no miss beside it (S11 journey, D4: every threat
            # answered). This page only talks about the miss, so there is no
            # move to talk about; nothing was lost.
            logger.info("home_two_student: %s for %s has no miss to talk about",
                        nxt.get("pick"), user_id)
        return _no_move(nxt) if with_day else None
    one = {**one, "tz": tz}        # "today" in his own day (game_line)
    if one.get("praise"):
        from services import praise_talk
        turns = praise_talk.turns(one)
    else:
        topic_key = (nxt.get("topic") or {}).get("key")
        _, before = await memory_of_move(db, user_id, one.get("game_id"), one.get("ply"), topic_key)
        one = {**one, "method": nxt.get("method"), "talked_before": before}
        turns = turns_for(one)
    if not turns:
        return _no_move(nxt) if with_day else None
    cid = conversation_id(one)
    # What he has already answered today, said back in order, so a reload
    # carries on from his answer instead of asking again (tester, 14 Dec).
    for payload in await _answers_so_far(db, user_id, cid):
        turns.extend(replayed(one, payload))
    topic = (nxt.get("topic") or {}).get("key")
    lesson = lesson_for(lesson_key(one))
    return {"id": cid, "mine": True, "turns": turns,
            # For the page's own events (seen, skipped): POST /coach/topic-event.
            "topic_key": topic, "pick": nxt.get("pick"),
            # What this talk teaches, in words, so a page can name one lesson.
            "lesson": lesson["label"] if lesson else None}


# --------------------------------------------------------------------------
# Home 1's "did it hold?" (9G journey, coordinator 17 Dec)
# --------------------------------------------------------------------------
# Home 1 (/home) promises "I'll tell you how it looks tomorrow" and had nothing
# that did. The watch's verdict on new games is that answer: the same read
# Home 2 uses (next_conversation), shown only when its pick is a follow-up.
# Words are fixed, simple, and carry no numbers; the chess (which move) is the
# stored chance itself, never written by a model.
FOLLOW_UP_WORDS = {
    "held": ("Yes.", "you got it right in a new game.", "See the move you got right"),
    "partly": ("Partly.", "you got it right in a new game, and it also came back.", "See where it came back"),
    "not_yet": ("Not yet.", "it came back in a new game. Let's look at it together.", "See where it came back"),
}


def follow_up_line(nxt: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """Home 1's follow-up line from a next_conversation answer, or None when
    its pick is not a follow-up or names no move. Pure."""
    from services.coaching_objective import objective_title

    pick = nxt.get("pick")
    if pick == "follow_up_applied":
        state = "partly" if nxt.get("also") else "held"
        move = nxt.get("also") or nxt.get("moment")
    elif pick == "follow_up_repeated":
        state, move = "not_yet", nxt.get("moment")
    else:
        return None
    if not (move or {}).get("game_id"):
        return None
    key = (nxt.get("topic") or {}).get("key")
    title = objective_title(key)
    lead, rest, link = FOLLOW_UP_WORDS[state]
    since = f"Since we talked about {title[:1].lower() + title[1:]}, " if title else "Since we last talked, "
    number = move.get("move_number")
    return {
        "state": state, "pick": pick, "topic_key": key,
        "question": "Did it hold?",
        "text": f"{lead} {since}{rest}",
        "link": link,
        "href": f"/game/{move['game_id']}" + (f"?move={number}" if number else ""),
        # The stored move, for a board later and for the journey's evidence.
        "move": {k: move.get(k) for k in ("game_id", "ply", "move_number", "fen_before", "move_san", "outcome")},
        "verdict": (nxt.get("evidence") or {}).get("verdict"),
        "same_visit": bool(nxt.get("same_visit")),
    }


async def home_follow_up(db: Any, user_id: str, write: bool = True,
                    tz: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Home 1's "did it hold?" line, or None. The read is Home 2's own
    (next_conversation with the day card's time zone), so the two homes give
    the same answer in one visit. `write=False` for view-as. Never raises."""
    from services import coaching_relationship as cr

    try:
        nxt = await cr.next_conversation(db, user_id, write=write, tz_name=tz)
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("home_two_student: follow-up unread for %s (%s)", user_id, str(exc)[:160])
        return None
    return follow_up_line(nxt)


async def memory_of_move(db: Any, user_id: str, game_id: Any, ply: Any,
                         topic_key: Any = None) -> tuple:
    """(method, earlier talks) for a move, read from coach memory: the method
    its last selection carried, and how many OTHER moves of the same topic
    were talked through before. Read only. (None, 0) when nothing is known."""
    from services import coaching_relationship as cr

    ref_id = f"{game_id}:{ply}"
    query: Dict[str, Any] = {"user_id": user_id}
    if topic_key:
        query["topic_key"] = topic_key
    else:
        query["events"] = {"$elemMatch": {"type": "selected", "ref.id": ref_id}}
    try:
        doc = await db[cr.COLLECTION].find_one(query, {"_id": 0, "events": 1})
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("home_two_student: coach memory unread (%s)", str(exc)[:160])
        return None, 0
    events = (doc or {}).get("events") or []
    chosen = [e for e in events if e.get("type") == "selected"
              and str((e.get("ref") or {}).get("id")) == ref_id]
    method = chosen[-1].get("method") if chosen else None
    others = {str((e.get("ref") or {}).get("id")) for e in events
              if e.get("type") == "discussed" and str((e.get("ref") or {}).get("id")) != ref_id}
    return method, len(others)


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
    keep = {k: payload[k] for k in ("turn_id", "choice", "said", "move", "move_san", "typed")
            if payload.get(k) not in (None, "", False)}
    said = str(keep.get("said") or "")[:2000]
    if said:
        keep["said"] = said
    typed = bool(said or keep.get("typed"))
    mode = "typed" if typed else ("board" if keep.get("move") else "tapped")
    # A typed answer whose words are not kept is kept as its reading only:
    # never as the label of a choice he did not tap (9G-R148 gate, 18 Dec).
    shown = said if said else ("" if typed else (keep.get("move_san")
                                                  or _label(str(keep.get("choice") or ""), one)))
    now = datetime.now(timezone.utc)
    try:
        await db.reflection_sessions.update_one(
            {"reflection_id": f"{SURFACE}_{cid}_{turn_id}_{user_id}"},
            {"$set": {"reflection_id": f"{SURFACE}_{cid}_{turn_id}_{user_id}",
                      "reflection_kind": REFLECTION_KIND, "surface": SURFACE,
                      "user_id": user_id, "conversation_id": cid, "payload": keep,
                      "updated_at": now, "insight": turn_id,
                      "answer": shown,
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
    """The moment this talk is about, looked up again. None if that move no
    longer reads as a moment, and then the coach claims nothing about it."""
    game_id, ply = _said_of(conversation)
    try:
        return await moment_at(db, user_id, game_id, ply)
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("home_two_student: moment gone for %s (%s)", user_id, str(exc)[:160])
    return None


def reading_only(payload: Mapping[str, Any], turns: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """The answer as kept when only the reading of his words may be kept
    (Ask your coach on Home 1, signed 17 Dec: "keep only the reading, not the
    student's words"): his typed words leave, and the code the board read
    them as (read_said puts it on his turn) takes their place."""
    keep = {k: v for k, v in payload.items() if k != "said"}
    if str(payload.get("said") or "").strip():
        keep["choice"] = next((str(t.get("read") or "") for t in turns
                               if t.get("kind") == "student" and t.get("read")), "")
        # He typed it: a reload says so instead of showing a choice's label.
        keep["typed"] = True
    return keep


async def answer(db: Any, user_id: str, payload: Mapping[str, Any],
                 keep_words: bool = True) -> Dict[str, Any]:
    """What the coach says back. No turns means the talk is done for today.

    `keep_words=False`: what is remembered holds the reading of his words,
    never the words (reading_only)."""
    turn_id = str(payload.get("turn_id") or "")
    # A move is played ON THE BOARD, so it arrives under the board's own id,
    # not the question's: the question beside it only holds the words. Taking
    # BOARD_ASK alone ended the talk the moment he found the piece.
    if turn_id == BOARD:
        turn_id = BOARD_ASK
    if turn_id == SHOW:
        turn_id = SHOW_ASK
    from services import praise_talk

    if turn_id in (praise_talk.ASK, praise_talk.FOLLOW):
        # The praise talk's one question: the move is read again as a good move.
        game_id, ply = _said_of(payload.get("conversation_id"))
        one = await praise_talk.good_move_at(db, user_id, game_id, ply)
        turns = _reply(one, payload)
        if turns and one:
            await _remember(db, user_id, one, str(payload.get("conversation_id")),
                            payload if keep_words else reading_only(payload, turns))
        return {"turns": turns}
    if turn_id not in (ASK, AGAIN, WONDER, BOARD_ASK, FOLLOW, SHOW_ASK):
        return {"turns": []}
    one = await _the_moment_again(db, user_id, payload.get("conversation_id"))
    if one:
        # The method the talk opened with, as coach memory selected it.
        method, before = await memory_of_move(db, user_id, one.get("game_id"), one.get("ply"))
        one = {**one, "method": method, "talked_before": before}
    turns = _reply(one, {**payload, "turn_id": turn_id})
    if turns and one:
        kept = {**payload, "turn_id": turn_id}
        await _remember(db, user_id, one, str(payload.get("conversation_id")),
                        kept if keep_words else reading_only(kept, turns))
    return {"turns": turns}


def _tapped_ids(one: Optional[Mapping[str, Any]]) -> set:
    """Every answer id a tap on this talk can send."""
    known = (choices_for(one) if one else []) + CHOICES + [MISJUDGED] + list(CLOCK_CHOICES.values())
    return {c["id"] for c in known}


def _was_typed(one: Optional[Mapping[str, Any]], payload: Mapping[str, Any]) -> bool:
    """A kept answer he typed: marked so since 18 Dec, or, on an older row,
    a code no tap sends ("unread", a reading of his words)."""
    if payload.get("typed"):
        return True
    if payload.get("said") or payload.get("move"):
        return False
    choice = str(payload.get("choice") or "")
    return bool(choice) and choice not in _tapped_ids(one)


def replayed(one: Optional[Mapping[str, Any]], payload: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """A kept answer said back after a reload. A tap or a move gets the reply
    it got (_reply). A typed answer kept as its reading only (his words are
    not kept) is said back as "You answered in your own words.", never as a
    choice he did not make, and the coach carries on from the reading; a
    reading that settles nothing is asked again (9G-R148 gate, 18 Dec)."""
    if (one or {}).get("praise") or not _was_typed(one, payload) or payload.get("said"):
        return _reply(one, payload)
    turn_id = str(payload.get("turn_id") or "")
    code = str(payload.get("choice") or "")
    mine = _you(turn_id, OWN_WORDS)
    mine["read"] = code or "unread"
    settled = (_tapped_ids(one) - {"unsure"}) | {"missed_threat"}
    return with_method_line(said_once(_shaped(one, turn_id, _replayed_turns(one, turn_id, code, mine, settled)),
                                      one), payload.get(METHOD_CHANGED))


def _replayed_turns(one: Optional[Mapping[str, Any]], turn_id: str, code: str,
                    mine: Dict[str, Any], settled: set) -> List[Dict[str, Any]]:
    if turn_id == ASK:
        if code in settled:
            return [mine] + reply_turns(one, code, "")[1:]
        return [mine, follow_up(one, "unread", "")]
    if turn_id == FOLLOW:
        if code == MISJUDGED["id"]:
            return [mine] + misjudged_end(one)
        if code in CLOCK_HEARD:
            return ([mine, {"id": "s1h4", "kind": "say", "lines": [CLOCK_HEARD[code]]}]
                    + _lesson(one) + _then_a_game([habit(one)], one))
        if code in settled:
            return [mine] + reply_turns(one, code, "")[1:]
        # The follow-up was the last question in words: what cannot be
        # checked is kept, as when it was first said.
        return [mine, {"id": "s1h4", "kind": "say", "lines": [KEPT]}] + _lesson(one) + _then_a_game([habit(one)], one)
    # A free answer to a later question (what he hoped, what he expected):
    # nothing to replay without his words, so that question stays open.
    return []


def _reply(one: Optional[Mapping[str, Any]], payload: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """What the coach says back to one answer. Pure, so a saved answer gets
    the same reply after a reload as it got when it was given."""
    turn_id = str(payload.get("turn_id") or "")
    if (one or {}).get("praise"):
        from services import praise_talk
        if turn_id not in (praise_talk.ASK, praise_talk.FOLLOW):
            return []
        return praise_talk.reply(one, str(payload.get("choice") or ""),
                                 str(payload.get("said") or "").strip(), turn_id)
    if turn_id == ASK:
        turns = _shaped(one, turn_id, reply_turns(one, str(payload.get("choice") or ""),
                                                  str(payload.get("said") or "").strip()))
    else:
        # The second step of the two replies that have one. Nothing to say to an
        # answer that did not arrive, so the talk waits rather than moving on.
        turns = _shaped(one, turn_id, after_the_second_question(one, turn_id, payload) or [])
    return with_method_line(said_once(turns, one), payload.get(METHOD_CHANGED))


def said_once(turns: List[Dict[str, Any]], one: Optional[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """The habit is said once: when the lesson board's note already ends on it
    (nothing about the better move was proved, moment_reason.reason_for), the
    closing words do not say it again."""
    rule = habit(one)
    if not rule or not any(t.get("id") == LESSON and str(t.get("note") or "").endswith(rule)
                           for t in turns):
        return turns
    return [dict(t, lines=[x for x in t.get("lines") or [] if x != rule]) if t.get("id") == "s1r" else t
            for t in turns]


# On a kept answer: the teaching method this answer changed (set by
# coaching_relationship.home_answered once read_explanation really changed
# it), so a reload says the same thing the first reply did.
METHOD_CHANGED = "method_changed"
SAID_METHODS = ("did_not_see", "miscalculated")
TRY_IN_GAME = "This time, let us try it in a game."


def with_method_line(turns: List[Dict[str, Any]], method: Any) -> List[Dict[str, Any]]:
    """The practice change his answer made, said to him (coaching_objective.
    METHOD_REASONS, the words the day card uses). Only for a method that
    changes the practice: the clock's practice may not be ready, and then
    nothing changed for him to hear (22 Dec: "my coach took up my
    reflection, but what does it do with it?")."""
    if method not in SAID_METHODS or not turns:
        return turns
    from services.coaching_objective import METHOD_REASONS

    line = METHOD_REASONS[method]
    out = [dict(t) for t in turns]
    at = next((i for i, t in enumerate(out) if t.get("id") == "s1r"), None)
    if at is not None:
        lines = [x for x in out[at].get("lines") or [] if x != line]
        # Before "This time, let us try it in a game.", which leads to the game.
        end = next((k for k, x in enumerate(lines) if str(x).endswith(TRY_IN_GAME)), len(lines))
        out[at]["lines"] = lines[:end] + [line] + lines[end:]
        return out
    said = {"id": "s1m", "kind": "say", "lines": [line]}
    if out[-1].get("kind") == "ask":
        return out[:-1] + [said, out[-1]]
    return out + [said]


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
