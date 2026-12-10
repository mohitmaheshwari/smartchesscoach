"""One moment from the student's own game, taught on Home's board.

Which position, and whether an answer is right, come from
services/objective_practice.py: the same positions, the same marking and the
same store (`training_solve_attempts`) as practice everywhere else. What is
added here is the conversation after a wrong move:

    play the other side   Can you see what they do now?
    one tap               Which is closest to what happened?

so what is taught next can follow the reason, and only a reason the student
showed or told us. A reason is never guessed. One answer is one answer.

The position being taught is kept on the server, so the browser never holds
the answer and cannot change the question.
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Mapping, Optional, Tuple

import chess

from services import diagnostic_teaching as dt
from services import objective_practice as op

logger = logging.getLogger(__name__)

KEEP_FOR = timedelta(hours=24)      # an unanswered position stays put this long
LOOK_AGAIN = timedelta(hours=6)     # no position found: don't search again before this

SAFETY, THREATS, TACTIC = "piece_safety", "opponent_threats", "missed_tactic"

ABOUT = {SAFETY: "Keeping your pieces safe", THREATS: "Seeing what they threaten",
         TACTIC: "Spotting what you can win"}
HINT = {SAFETY: "Look hard at the square your piece is going to. Could anything of theirs take it there?",
        TACTIC: "Check every capture first, then every check."}

# What each tap means. "unsure" is a real answer and means we don't know.
CAUSE = {"not_seen": "not_seen", "miscounted": "miscounted", "worth_it": "misjudged",
         "doubted": "doubted", "unsure": "unknown"}
CHOICES = {
    SAFETY: {"not_seen": "I didn't see they could take it",
             "miscounted": "I saw it, but thought I'd get it back",
             "worth_it": "I saw it, and thought it was worth it",
             "unsure": "I'm not sure"},
    THREATS: {"not_seen": "I didn't see what they wanted",
              "miscounted": "I saw it, but thought my move stopped it",
              "worth_it": "I saw it, and thought my plan mattered more",
              "unsure": "I'm not sure"},
    TACTIC: {"not_seen": "I didn't see that move",
             "miscounted": "I saw it, but thought it didn't work",
             "doubted": "I saw it, but didn't trust it",
             "worth_it": "I saw it, and liked mine better",
             "unsure": "I'm not sure"},
}
AFTER_TAP = {
    SAFETY: {"not_seen": "That helps me. So before you let go of a piece, look at every one of theirs that can reach its square.",
             "miscounted": "That helps me. So it's the counting we'll work on: how many of yours guard the square, and how many of theirs hit it.",
             "worth_it": "That helps me. Giving a piece up is fine when you can name what you get for it. Let's look at how to tell.",
             "unsure": "That's fine. Next time, stop on the square before you let go, and ask who can take you there."},
    THREATS: {"not_seen": "That helps me. So after each of their moves, ask what it wants before you think about yours.",
              "miscounted": "That helps me. So play your move in your head, then play theirs, and see if the threat is really gone.",
              "worth_it": "That helps me. Your own plan is good, once you've checked that theirs isn't faster. Let's look at how to tell.",
              "unsure": "That's fine. Next time, ask what their last move wants before you choose yours."},
    TACTIC: {"not_seen": "That helps me. So look at every check and capture first, even the silly ones.",
             "miscounted": "That helps me. So we'll practise playing their best reply in your head before you say no.",
             "doubted": "That helps me. So next time, look for their best answer to it. If you can't find one, trust it.",
             "worth_it": "That helps me. When there's something to win, it usually comes before a quiet move. Let's look at how to tell.",
             "unsure": "That's fine. Next time, go through every check and capture before you settle on a move."},
}


class CannotAnswer(Exception):
    """The answer is not about the position being taught."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def sort_of(s: Mapping[str, Any]) -> str:
    """Which conversation to have. Everything from the diagnostic has one move to find."""
    return TACTIC if s.get("diagnostic") else str(s["topic_key"])


def _colour(white: bool) -> str:
    return "white" if white else "black"


def title_for(topic: Optional[str]) -> str:
    return ABOUT.get(str(topic or ""), "Your own games")


# ---------------------------------------------------------------------------
# choosing the position
# ---------------------------------------------------------------------------
KEPT = ("topic_key", "position_id", "fen", "student_color", "played_before", "played_before_uci", "target_moves",
        "accepted_moves", "source")


def _keep(situation: Mapping[str, Any]) -> Dict[str, Any]:
    kept = {k: situation.get(k) for k in KEPT}
    kept["ranking"] = [{k: m.get(k) for k in ("uci", "san", "order")} for m in situation.get("ranking") or []]
    return kept


def still_good(moment: Optional[Mapping[str, Any]], now: Optional[datetime] = None) -> bool:
    """An unfinished position the student may come back to."""
    if not moment or not moment.get("situation") or moment.get("finished_at"):
        return False
    at = op._as_datetime(moment.get("at"))
    return bool(at and (now or _now()) - at < KEEP_FOR)


def topics_to_try(focus_topic: Optional[str]) -> List[str]:
    """Only what we're working on: naming one thing and teaching another is
    worse than no board. With no focus yet, or when it's time to think (any
    position will do), keeping pieces safe: the one needing no engine."""
    if op.practice_objective_for(focus_topic):
        return [str(focus_topic)]
    return [SAFETY] if focus_topic in (None, "", "time_management") else []


async def choose(db, user_id: str, focus_topic: Optional[str], idea: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """A new position to teach, or None. May ask the engine: not for every visit.
    With `idea`, one they missed in the diagnostic: no engine, and nothing else."""
    if idea:
        got = await dt.missed_position(db, user_id, idea)
        return {"situation": got, "user_id": user_id, "at": _now().isoformat(), "tries": 0, "hint": False} if got else None
    for topic in topics_to_try(focus_topic):
        got = await op.select_practice_situation(db, user_id, focus={"topic_key": topic})
        if got.get("has_practice") and _legal(got.get("fen")):
            return {"situation": _keep(got), "user_id": user_id, "at": _now().isoformat(), "tries": 0, "hint": False}
    return None


def _legal(fen: Optional[str]) -> bool:
    try:
        return any(chess.Board(str(fen)).legal_moves)
    except ValueError:
        return False


# ---------------------------------------------------------------------------
# drawing it
# ---------------------------------------------------------------------------
def _ask(s: Mapping[str, Any]) -> str:
    """Why we're looking at this one, without giving it away: which piece they
    moved, but not where to, and not what was wrong with it. Help is for the
    hint, and the story comes after they move."""
    board = chess.Board(s["fen"])
    uci = op._as_uci(s["fen"], s.get("played_before_uci") or s.get("played_before") or "")
    if not uci:
        return "What would you play?"
    if s["topic_key"] != SAFETY:
        return "I'd have played something else here. What would you play?"
    piece = board.piece_at(chess.parse_square(uci[:2]))
    name = chess.piece_name(piece.piece_type)
    which = f"your {name}" if len(board.pieces(piece.piece_type, piece.color)) == 1 else f"your {name} from {uci[:2]}"
    for m in board.legal_moves:                        # is there somewhere else to put it?
        if m.uci()[:2] == uci[:2] and m.uci()[2:4] != uci[2:4] \
                and op.grade_attempt({"topic_key": SAFETY, "fen": s["fen"]}, m.uci())["verdict"] == "met":
            return f"You moved {which}. I'd have put it somewhere else. Where would you put it?"
    return f"You moved {which}. I'd have left it where it was. What would you play?"


def _first_step(s: Mapping[str, Any]) -> Dict[str, Any]:
    board = chess.Board(s["fen"])
    return {"step": "move", "ask": dt.ask(s) if s.get("diagnostic") else _ask(s),
            "fen": s["fen"],
            "side_to_move": _colour(board.turn), "input": "move", "choices": None}


def _recall(s: Mapping[str, Any]) -> str:
    """Which moment this was, and nothing about what went wrong in it."""
    if s.get("diagnostic"):
        return dt.recall(s)
    return f"You had {_colour(chess.Board(s['fen']).turn).capitalize()} here, in one of your own games."


def _in_the_game(s: Mapping[str, Any], now: Optional[str] = None) -> str:
    """What they played in the game, told once they've moved. What the board and
    the stored proof say, no more: that a piece COULD be taken, not that it was."""
    if s.get("diagnostic"):
        return ""
    board = chess.Board(s["fen"])
    uci = op._as_uci(s["fen"], s.get("played_before_uci") or s.get("played_before") or "")
    if not uci:
        return ""
    if uci == now:
        return "That's what you played in the game too."
    played = board.san(chess.Move.from_uci(uci)).rstrip("+#")
    piece = chess.piece_name(board.piece_at(chess.parse_square(uci[:2])).piece_type)
    return {SAFETY: f"In the game you put your {piece} on {uci[2:4]}, where they could take it.",
            THREATS: f"In the game you played {played}, which didn't deal with what they wanted.",
            TACTIC: f"In the game you played {played}."}.get(str(s["topic_key"]), "")


def view(moment: Mapping[str, Any]) -> Dict[str, Any]:
    s = moment["situation"]
    idea = s.get("diagnostic")
    white = (chess.Board(s["fen"]).turn == chess.WHITE) != bool(s.get("theirs"))
    return {"type": "position", "position_id": s["position_id"],
            "title": "One you tried before" if idea else "From your own game", "from_game": not idea,
            "about": dt.about(idea) if idea else title_for(s["topic_key"]), "say": _recall(s),
            "orientation": _colour(white), "hint_ready": True, "step": _first_step(s)}


def hint(s: Mapping[str, Any]) -> str:
    if s.get("diagnostic"):
        return dt.hint(s)
    if s.get("topic_key") == THREATS:
        return op.practice_hint(s)
    return HINT.get(str(s.get("topic_key")), "Look at what they can do after your move.")


def _thought_step(s: Mapping[str, Any], fen: str, about: str) -> Dict[str, Any]:
    return {"step": "thought", "ask": about, "fen": fen, "side_to_move": _colour(chess.Board(fen).turn),
            "input": "choice",
            "choices": [{"id": k, "label": v} for k, v in CHOICES[sort_of(s)].items()]}


def _answer(verdict: str, say: str, fen: str, *, last_move=None, arrows=None, next=None,
            finished=False, can_retry=False) -> Dict[str, Any]:
    return {"verdict": verdict, "say": say, "fen": fen, "last_move": last_move, "arrows": arrows or [],
            "next": next, "finished": finished, "can_retry": can_retry}


# ---------------------------------------------------------------------------
# what they can do about it
# ---------------------------------------------------------------------------
def _mates(board: chess.Board) -> List[chess.Move]:
    out = []
    for m in board.legal_moves:
        board.push(m)
        if board.is_checkmate():
            out.append(m)
        board.pop()
    return out


def _wins_on(board: chess.Board, square: int) -> List[chess.Move]:
    """Captures on this square that come out ahead, best first."""
    from services.legal_exchange_verifier import independent_exchange_gain

    got = []
    for m in board.legal_moves:
        if m.to_square == square and board.is_capture(m):
            try:
                gain = independent_exchange_gain(board, square, forced_first=m)
            except ValueError:
                continue
            if gain > 0:
                got.append((gain, m))
    return [m for _, m in sorted(got, key=lambda g: (-g[0], g[1].uci()))]


def replies(s: Mapping[str, Any], played: chess.Move) -> Tuple[str, List[str]]:
    """(the board after the student's move, the replies that punish it)."""
    board = chess.Board(s["fen"])
    board.push(played)
    found: List[chess.Move] = []
    if s["topic_key"] == SAFETY:
        found = _wins_on(board, played.to_square)
    elif s["topic_key"] == THREATS:
        threat = op._nameable_threat(s["fen"]) or {}
        square = threat.get("threat_square")
        if threat.get("threat_kind") == "loses_material" and square:
            found = _wins_on(board, chess.parse_square(square))
        elif threat.get("threat_kind") == "pawn_about_to_promote" and square:
            found = [m for m in board.legal_moves if m.from_square == chess.parse_square(square)]
        # A queen on the board beats the pawn it came from; mate beats both.
        found = _mates(board) or found
    return board.fen(), [m.uci() for m in found]


def _punished(fen_after: str, uci: str) -> str:
    """What that reply does, in words the board proves."""
    board = chess.Board(fen_after)
    move = chess.Move.from_uci(uci)
    mover, taken = board.piece_at(move.from_square), board.piece_at(move.to_square)
    to = chess.square_name(move.to_square)
    who = chess.piece_name(mover.piece_type)
    board.push(move)
    if board.is_checkmate():
        return f"their {who} goes to {to}, and that's checkmate."
    if move.promotion:
        return f"their pawn reaches {to} and becomes a {chess.piece_name(move.promotion)}."
    if not taken:
        near = who == "pawn" and to[1] in "27"
        return f"their {who} goes to {to}{', one step from a new queen' if near else ''}."
    back = any(m.to_square == move.to_square for m in board.legal_moves if board.is_capture(m))
    tail = "and you don't get enough back." if back else "and you can't take back."
    return f"their {who} takes your {chess.piece_name(taken.piece_type)} on {to}, {tail}"


def _named(san: Optional[str]) -> str:
    """Rd8# reads as code. "Rd8, checkmate" is what a coach says."""
    san = str(san or "")
    return f"{san[:-1]}, checkmate" if san.endswith("#") else san.rstrip("+")


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


# ---------------------------------------------------------------------------
# one answer
# ---------------------------------------------------------------------------
def play(moment: Dict[str, Any], step: str, *, move: Optional[str] = None, choice: Optional[str] = None
         ) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
    """Answer one step. Changes `moment` (what is kept between steps).

    Returns (what the page draws, the attempt to record, the facts to add to
    the last attempt). Board only; no engine, no AI.
    """
    if step == "move":
        return _move(moment, str(move or ""))
    if step == "reply":
        return _reply(moment, str(move or ""))
    if step == "thought":
        return _thought(moment, str(choice or ""))
    raise CannotAnswer("unknown step")


def _was_played(s: Mapping[str, Any]) -> Optional[str]:
    return op._as_uci(s["fen"], s.get("played_before_uci") or s.get("played_before") or "")


def _finish(moment: Dict[str, Any]) -> None:
    moment["finished_at"] = _now().isoformat()
    moment["waiting"] = None


def _move(moment, text):
    s = moment["situation"]
    uci = op._as_uci(s["fen"], text)
    if not uci:
        return _answer("cannot_tell", "That move isn't possible here. Try another.", s["fen"],
                       next=_first_step(s)), None, None
    played = chess.Move.from_uci(uci)
    squares = [uci[:2], uci[2:4]]
    graded = dt.grade(s, uci) if s.get("diagnostic") else op.grade_attempt(s, uci)
    verdict, topic = graded.get("verdict"), sort_of(s)
    so = f" {dt.explain(s)}".rstrip() if s.get("diagnostic") else ""
    was = f" {_in_the_game(s)}".rstrip()           # only said once there's nothing left to find
    again = f"{_in_the_game(s, uci)} " if uci == _was_played(s) else ""
    if verdict == "unmeasured":
        # Looked at, not marked. Nothing is written down as right or wrong.
        moment["not_scored"] = int(moment.get("not_scored") or 0) + 1
        say = ("I can't judge a pawn or king move here. Try a knight, bishop, rook or queen." if topic == SAFETY
               else "I can't judge that one. Try another move.")
        return _answer("cannot_tell", say, s["fen"], next=_first_step(s)), None, None

    helped = bool(moment.get("hint") or moment.get("tries"))
    moment["tries"] = int(moment.get("tries") or 0) + 1
    moment["finished_at"] = None
    moment["last_attempt"] = attempt_id = uuid.uuid4().hex
    said = {}

    def record(out):
        situation = {**s, "source": s.get("source") or {}}
        row = op.attempt_record(moment["user_id"], situation, uci, {**graded, "coaching": out["say"]},
                                assistance=op.ASSIST_HINT if helped else op.ASSIST_NONE)
        return {**row, **said, "attempt_id": attempt_id, "surface": "home"}

    board = chess.Board(s["fen"])
    piece = chess.piece_name(board.piece_at(played.from_square).piece_type)
    san = board.san(played)
    after = board.copy()
    after.push(played)
    if verdict in ("met", "sound_alternative"):
        _finish(moment)
        moment["result"] = "found" if verdict == "met" else "good_move"
        moment["helped"] = helped
        if verdict == "sound_alternative":
            want = op._as_san(s["fen"], (s.get("target_moves") or [""])[0])
            out = _answer("good_move", f"That's a good move. There was one more I wanted you to see: {want}." if want
                          else "That's a good move.", after.fen(), last_move=squares, finished=True, can_retry=True)
        else:
            say = {SAFETY: f"Yes. Your {piece} is safe on {squares[1]}.",
                   THREATS: "Yes. That deals with what they wanted.",
                   TACTIC: f"Yes! {_named(san)}.{so}"}.get(topic, "Yes.") + was
            out = _answer("right", say, after.fen(), last_move=squares, finished=True)
        return out, record(out), None

    moment["result"] = "missed"
    moment["helped"] = helped
    if topic == TACTIC:
        if moment["tries"] == 1 and not s.get("theirs"):
            look = dt.hint(s) if s.get("diagnostic") else "Look at every check and every capture, then try once more."
            out = _answer("not_yet", f"{again}There's something better here. {look}", s["fen"], next=_first_step(s))
            return out, record(out), None
        target = str((s.get("target_moves") or [""])[0])
        want = op._as_san(s["fen"], target)
        moment["waiting"] = "thought"
        out = _answer("shown", f"The move {'to watch for' if s.get('theirs') else 'I was looking for'} is {_named(want)}.{so}", s["fen"],
                      arrows=[[target[:2], target[2:4], "green"]],
                      next=_thought_step(s, s["fen"], f"What happened with {want.rstrip('#+')}?"))
        return out, record(out), None

    fen_after, punish = replies(s, played)
    if not punish:
        # Marked as not dealing with it, with no single reply to point at.
        _finish(moment)
        say = (f"They can still take your {piece} there. Have another look." if topic == SAFETY
               else "That doesn't deal with what they want. Have another look.")
        out = _answer("not_yet", say, fen_after,
                      last_move=squares, finished=True, can_retry=True)
        return out, record(out), None
    moment.update(waiting="reply", fen_after=fen_after, punish=punish, played=uci)
    say = again + ("That square isn't safe. Let's see why." if topic == SAFETY else "That leaves you a problem. Let's see it.")
    ask = (f"Now play for them. What would you do about the {piece} on {squares[1]}?" if topic == SAFETY
           else "Now play for them. What's the move you'd be afraid of?")
    out = _answer("not_yet", say, fen_after, last_move=squares,
                  next={"step": "reply", "ask": ask, "fen": fen_after,
                        "side_to_move": _colour(chess.Board(fen_after).turn), "input": "move", "choices": None})
    return out, record(out), None


def _reply(moment, text):
    if moment.get("waiting") != "reply":
        raise CannotAnswer("no reply was asked for")
    s, fen = moment["situation"], moment["fen_after"]
    played = moment["played"]
    mine = [played[:2], played[2:4]]
    uci = op._as_uci(fen, text)
    if not uci:
        return _answer("cannot_tell", "That move isn't possible here. Try another of theirs.", fen, last_move=mine,
                       next={"step": "reply", "ask": "What would you play for them?", "fen": fen,
                             "side_to_move": _colour(chess.Board(fen).turn), "input": "move", "choices": None}), None, None
    if uci[:4] in [p[:4] for p in moment["punish"]]:
        uci = uci if uci in moment["punish"] else next(p for p in moment["punish"] if p[:4] == uci[:4])
        board = chess.Board(fen)
        board.push(chess.Move.from_uci(uci))
        moment["waiting"] = "thought"
        ask = "Which is closest to what happened when you picked your move?"
        return (_answer("right", _cap(f"yes: {_punished(fen, uci)}"), board.fen(), last_move=[uci[:2], uci[2:4]],
                        arrows=[[uci[:2], uci[2:4], "red"]], next=_thought_step(s, board.fen(), ask)),
                None, {"reply_found": True})
    best = moment["punish"][0]
    _finish(moment)
    moment["cause"] = "not_seen"
    return (_answer("shown", f"Here's the one to see: {_punished(fen, best)}", fen, last_move=mine,
                    arrows=[[best[:2], best[2:4], "red"]], finished=True, can_retry=True),
            None, {"reply_found": False, "cause": "not_seen", "cause_from": "board"})


def _thought(moment, choice):
    if moment.get("waiting") != "thought":
        raise CannotAnswer("no question was asked")
    s = moment["situation"]
    if choice not in CHOICES[sort_of(s)]:
        raise CannotAnswer("not one of the choices")
    _finish(moment)
    moment["cause"] = CAUSE[choice]
    return (_answer("thanks", AFTER_TAP[sort_of(s)][choice], s["fen"], finished=True, can_retry=True),
            None, {"thought": choice, "cause": CAUSE[choice], "cause_from": "student"})
