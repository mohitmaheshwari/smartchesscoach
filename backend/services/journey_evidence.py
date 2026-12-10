"""What a student's own games show about him, for "Your Chess Journey".

chessguru_tasks/P2_progress_chess_journey.md, sections 4, 5, 6 and 9. This
module only reads what the codebase already stores (move_observations, games)
and turns it into FACTS: one true sentence each, with the count behind it, what
it may and may not mean, and the moves it came from.

services/journey_note.py hands the facts to the coach, who may connect and
weigh them but may not add one. So the rule here is the tight one: a sentence
that comes out of this file must be true of the board, the clock or the result.
Anything about WHY goes in `may_mean`, always as a possibility, beside another
reading.

Pure functions. The only database reads are in `read_games`.
"""
from __future__ import annotations

import io
import math
import statistics
from collections import Counter, defaultdict
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import chess
import chess.pgn

from services.game_outcome import lost_on_time, user_lost, user_outcome, user_won

GAMES_READ = 60             # games whose moves are read
GAMES_LISTED = 120          # games whose result alone is read
RECENT = 10                 # "lately", the window services.progress_chances uses
CLAMP = 600                 # beyond this a side is simply winning
SLIP = 150
AHEAD, BEHIND = 300, -300
QUICK = 0.4                 # services.reader_context.QUICK_FRACTION
OPENING_OVER = 10

DIMENSIONS = (
    ("thinking", "Thinking habits and attention"),
    ("time", "Time and pressure"),
    ("judgment", "Confidence, calculation and judgment"),
    ("preferences", "How you like to play"),
    ("situations", "In different situations"),
    ("learning", "How you learn"),
)
SURE = {"clear": "I see this a lot", "likely": "I've seen this several times",
        "wondering": "I'm not sure about this yet"}

_PIECES = (chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN)
_WORTH = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5,
          chess.QUEEN: 9, chess.KING: 0}

Row = Mapping[str, Any]
Moves = Mapping[str, Sequence[Row]]


# --------------------------------------------------------------------------
# reading
# --------------------------------------------------------------------------
_GAME = {"_id": 0, "game_id": 1, "result": 1, "user_color": 1, "termination": 1, "platform": 1,
         "platform_game_id": 1, "url": 1, "pgn": 1, "played_at_utc": 1, "is_analyzed": 1,
         "user_rating": 1, "opponent_rating": 1, "white_rating": 1, "black_rating": 1}
_MOVE = {"_id": 0, "game_id": 1, "ply": 1, "move_number": 1, "color": 1, "fen_before": 1,
         "move_san": 1, "move_uci": 1, "cp_loss": 1, "eval_before": 1, "missed_pattern": 1,
         "subtype": 1, "time_spent_seconds": 1, "time_left_seconds": 1,
         "responded_to_threat": 1, "ignored_opponent_threat": 1,
         "punished_opponent_blunder": 1, "missed_opponent_blunder": 1,
         "was_castle": 1, "was_forcing": 1, "was_capture": 1, "decision_register": 1,
         "execution_quality": 1, "concept_used": 1,
         "destination_safety_exact": 1}


async def read_games(db: Any, user_id: str) -> Tuple[List[Dict[str, Any]], Dict[str, List[Dict[str, Any]]]]:
    """(his games newest first, {game_id: his moves in order}). Bounded, and
    never `game_analyses`."""
    from db_filters import ACTIVE_GAMES_FILTER
    from services.player_coach_file import dedupe_games
    from services.standard_chess import without_variants

    games = await (db.games.find({"user_id": user_id, **ACTIVE_GAMES_FILTER}, _GAME)
                   .sort("played_at_utc", -1).limit(GAMES_LISTED + 20).to_list(None))
    games = [g for g in dedupe_games(without_variants(games))
             if g.get("platform") not in ("coach", "chessguru")][:GAMES_LISTED]
    ids = [g["game_id"] for g in games if g.get("is_analyzed")][:GAMES_READ]
    if not ids:
        return games, {}
    found = await db.move_observations.find(
        {"user_id": user_id, "game_id": {"$in": ids}}, _MOVE).to_list(None)
    return games, moves_by_game(games, found)


def moves_by_game(games: Sequence[Row], found: Iterable[Row]) -> Dict[str, List[Dict[str, Any]]]:
    colour = {g["game_id"]: g.get("user_color") for g in games}
    out: Dict[str, List[Dict[str, Any]]] = {g["game_id"]: [] for g in games}
    for row in found:
        if row.get("game_id") in out and row.get("color") in (None, colour[row["game_id"]]):
            out[row["game_id"]].append(dict(row))
    for rows in out.values():
        rows.sort(key=lambda r: r.get("ply") or 0)
    return {gid: rows for gid, rows in out.items() if rows}


def with_moves(games: Sequence[Row], rows: Moves) -> List[Row]:
    return [g for g in games if rows.get(g["game_id"])]


# --------------------------------------------------------------------------
# small helpers
# --------------------------------------------------------------------------
def _clamp(value: float) -> int:
    return int(max(-CLAMP, min(CLAMP, value)))


def _mine(row: Row) -> Optional[float]:
    """`eval_before` is White's; this is how HE stood before the move."""
    raw = row.get("eval_before")
    if not isinstance(raw, (int, float)):
        return None
    return raw if row.get("color") == "white" else -raw


def standing(row: Row) -> Optional[int]:
    mine = _mine(row)
    return None if mine is None else _clamp(mine)


def after_move(row: Row) -> Optional[float]:
    """How he stood after it. Never `eval_after`: that field changes sides."""
    mine, loss = _mine(row), row.get("cp_loss") or 0
    return None if mine is None else mine - loss


def big_mistake(row: Row) -> bool:
    """A move that really changed how he stood.

    Mate scores make a raw loss meaningless, so both sides of the move are
    clamped first: going from winning by nine to winning by seven is not a
    mistake worth a word, and neither is a slip in a game already lost.
    """
    before, after = _mine(row), after_move(row)
    if before is None or after is None or before < BEHIND:
        return False
    return _clamp(before) - _clamp(after) >= SLIP


def odds(k: int, n: int, p: float, at_least: bool = True) -> float:
    """P(X >= k), or P(X <= k), for X ~ Binomial(n, p)."""
    if n <= 0:
        return 1.0
    p = min(max(p, 1e-9), 1 - 1e-9)
    span = range(k, n + 1) if at_least else range(0, k + 1)
    return min(1.0, sum(math.exp(
        math.lgamma(n + 1) - math.lgamma(i + 1) - math.lgamma(n - i + 1)
        + i * math.log(p) + (n - i) * math.log(1 - p)) for i in span))


def of(k: int, n: int) -> str:
    """"all 6", "none of the 6", "4 of the 6"."""
    if k == n:
        return f"all {n}"
    return f"none of the {n}" if not k else f"{k} of the {n}"


def times(n: int) -> str:
    return {0: "not once", 1: "once", 2: "twice"}.get(n, f"{n} times")


def how_often(k: int, n: int) -> str:
    """"about one move in 8", the way anybody would say it."""
    return f"about one move in {round(n / k)}" if k else "almost never"


def games_word(n: int) -> str:
    return f"{n} game" + ("" if n == 1 else "s")


def _board(fen: Any) -> Optional[chess.Board]:
    try:
        return chess.Board(str(fen))
    except (TypeError, ValueError):
        return None


def fact(id: str, dimension: str, kind: str, headline: str, text: str, *, sure: str = "likely",
         may_mean: Optional[str] = None, other: Optional[str] = None,
         counts: Sequence[Mapping[str, Any]] = (), how: Optional[str] = None,
         at: Sequence[Row] = (), ask: Optional[Mapping[str, Any]] = None,
         next: Optional[Mapping[str, Any]] = None, topic: Optional[str] = None,
         weight: float = 1.0) -> Dict[str, Any]:
    """`kind`: difficulty, strength, preference or noticed.
    `topic`: the learning objective it belongs to, if it belongs to one."""
    return {"id": id, "dimension": dimension, "kind": kind, "headline": headline, "text": text,
            "sure": sure, "may_mean": may_mean, "other": other, "counts": list(counts),
            "how": how, "at": list(at), "ask": ask, "next": next, "topic": topic, "weight": weight}


def count(label: str, part: int, whole: int, good: bool) -> Dict[str, Any]:
    return {"label": label, "part": part, "whole": whole, "good": good}


def ask(question: str, yes: str, no: str) -> Dict[str, Any]:
    return {"question": question, "answers": [
        {"key": "yes", "label": yes}, {"key": "no", "label": no},
        {"key": "unsure", "label": "Let's look together"}]}


_PLAY = {"label": "Play with your coach", "href": "/play-with-coach"}
_TACTICS = {"label": "Practise this", "href": "/training/pattern/missed_tactic"}


# --------------------------------------------------------------------------
# 1. thinking habits and attention
# --------------------------------------------------------------------------
def _paced(games: Sequence[Row], rows: Moves) -> List[Tuple[Row, bool]]:
    """(move, was it much quicker than he usually plays in that game?)"""
    out: List[Tuple[Row, bool]] = []
    for g in games:
        mine = [r for r in rows[g["game_id"]] if isinstance(r.get("time_spent_seconds"), (int, float))
                and (r.get("move_number") or 0) > OPENING_OVER]
        if len(mine) < 8:
            continue
        usual = statistics.median(r["time_spent_seconds"] for r in mine)
        if usual < 2:                     # everything is quick here, so quick says nothing
            continue
        out += [(r, r["time_spent_seconds"] <= QUICK * usual) for r in mine]
    return out


def thinking(games: Sequence[Row], rows: Moves) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    paced = _paced(games, rows)
    quick_all = sum(q for _, q in paced)
    slips = [(r, q) for r, q in paced if big_mistake(r)]
    n, fast = len(slips), sum(q for _, q in slips)
    n_games = len({r["game_id"] for r, _ in paced})
    if n >= 8 and quick_all >= 30:
        share = quick_all / len(paced)
        counts = [count("Quick moves", fast, quick_all, False),
                  count("When you take your time", n - fast, len(paced) - quick_all, False)]
        how = (f"Big mistakes in your last {n_games} games with a clock, after the opening. Quick means less than "
               "half the time you usually take in that game.")
        luck = odds(fast, n, share)
        if luck < 0.1:
            out.append(fact(
                "thinking.quick", "thinking", "difficulty", "Your quick moves go wrong more often",
                f"In your last {n_games} games you made {n} big mistakes, and {fast} of them were moves you "
                "played much faster than you usually do.",
                sure="likely" if luck < 0.02 else "wondering",
                may_mean="It looks like you see more when you give yourself the time.",
                other="Some of those may have been positions that simply felt familiar. I can't tell that from "
                      "the board.",
                counts=counts, how=how, at=[r for r, q in slips if q],
                ask=ask("Were you in a hurry on those, or did the move feel obvious?",
                        "I was rushing", "It felt obvious"),
                next={"text": "When a move feels obvious, give it one more look before you play it.", **_PLAY},
                weight=3))
        elif n >= 12 and fast * 5 <= n:
            only = ("none of them was a quick move" if not fast
                    else f"only {fast} of them {'was a quick move' if fast == 1 else 'were quick moves'}")
            out.append(fact(
                "thinking.not_hurry", "thinking", "difficulty", "Hurrying is not your problem",
                f"In your last {n_games} games you made {n} big mistakes, and {only}.",
                may_mean="So simply slowing down may not help much. What you look at while you think may matter more.",
                other="It could also be that the hard positions are the ones that take you time anyway.",
                counts=counts, how=how, at=[r for r, q in slips if not q],
                ask=ask("When you stop to think, whose ideas do you look at first?",
                        "Mine", "My opponent's"),
                next={"text": "While you think, spend the first moment on what your opponent wants.", **_PLAY},
                weight=2))

    good = [r for g in games for r in rows[g["game_id"]] if r.get("punished_opponent_blunder")]
    let_off = [r for g in games for r in rows[g["game_id"]] if r.get("missed_opponent_blunder")]
    n = len(good) + len(let_off)
    if n >= 12 and len(good) * 5 >= n * 3:
        out.append(fact(
            "thinking.punishes", "thinking", "strength", "You notice when they slip",
            f"Your opponents made {n} big mistakes in your last {len(games)} games, and you answered {len(good)} of "
            "them with a good move.",
            sure="clear" if len(good) * 4 >= n * 3 else "likely",
            may_mean="You seem to pay attention to what the other side does, and that is hard to teach.",
            counts=[count("Good answers to their mistakes", len(good), n, True)],
            how="A big mistake is a move that gives a lot away. A good answer keeps what they gave you.",
            at=[r for r in good if took_for_free(r)], weight=2))
    elif n >= 12 and len(let_off) * 2 >= n:
        out.append(fact(
            "thinking.lets_off", "thinking", "difficulty", "Their mistakes often go past you",
            f"Your opponents made {n} big mistakes in your last {len(games)} games, and after {len(let_off)} of them "
            "your next move let them off.",
            may_mean="You may be busy with your own plan at the moment they give you something.",
            other="Some of those chances were hard for anybody to see.",
            counts=[count("Chances that got away", len(let_off), n, False)],
            how="A big mistake is a move that gives a lot away.", at=let_off,
            ask=ask("After your opponent moves, do you look at what changed before going on with your plan?",
                    "Most of the time", "Not really"),
            next={"text": "After each of their moves, ask what it stopped protecting.", **_TACTICS},
            topic="missed_tactic", weight=2.5))
    return out


# --------------------------------------------------------------------------
# 2. time
# --------------------------------------------------------------------------
def _clock(rows: Sequence[Row]) -> Optional[Tuple[float, float]]:
    """(the clock he started with, what was left at his last move)"""
    left = [r["time_left_seconds"] for r in rows if isinstance(r.get("time_left_seconds"), (int, float))]
    return (max(left), left[-1]) if len(left) >= 8 and max(left) >= 60 else None


def _rates(games: Sequence[Row], rows: Moves,
           test: Callable[[Row, Any], Optional[bool]]) -> Tuple[Tuple[int, int], Tuple[int, int]]:
    """Big mistakes out of moves, where `test` is True and where it is False.
    Opening moves and moves from a lost position are left out of both."""
    sides = {True: [0, 0], False: [0, 0]}
    for g in games:
        clock = _clock(rows[g["game_id"]])
        for r in rows[g["game_id"]]:
            stood = standing(r)
            if stood is None or stood <= BEHIND or (r.get("move_number") or 0) <= OPENING_OVER:
                continue
            which = test(r, clock)
            if which is not None:
                sides[which][0] += big_mistake(r)
                sides[which][1] += 1
    return (sides[True][0], sides[True][1]), (sides[False][0], sides[False][1])


def _short_of_time(row: Row, clock: Any) -> Optional[bool]:
    left = row.get("time_left_seconds")
    if clock is None or not isinstance(left, (int, float)):
        return None
    return left <= 0.15 * clock[0]


def time_use(games: Sequence[Row], rows: Moves) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    clocked = [(g, c) for g, c in ((g, _clock(rows[g["game_id"]])) for g in games) if c]
    flagged = [g for g in games if lost_on_time(g)]
    lost = [(g, c) for g, c in clocked if user_lost(g) and not lost_on_time(g)]
    plenty = [g for g, (start, end) in lost if end >= start / 2]
    if len(flagged) >= 3:
        fine = [g for g in flagged if (after_move(rows[g["game_id"]][-1]) or BEHIND) > -150]
        out.append(fact(
            "time.flag", "time", "difficulty", "The clock is taking games from you",
            f"You ran out of time in {len(flagged)} of your last {len(games)} games"
            + (f", and in {len(fine)} of those you were not losing on the board." if len(fine) >= 2 else "."),
            sure="clear" if len(flagged) >= 5 else "likely",
            may_mean="Some of your time may be going into moves that don't need it.",
            other="It could also be that the games you play are a little too short for how carefully you think.",
            counts=[count("Games lost on the clock", len(flagged), len(games), False)],
            at=[rows[g["game_id"]][-1] for g in fine or flagged],
            ask=ask("When your time runs low, do you know where it went?", "Yes, on a few hard moves", "No idea"),
            next={"text": "Try one game with a longer clock and see if it feels different.", **_PLAY},
            topic="time_management", weight=3))
    elif len(lost) >= 6 and len(plenty) * 5 >= len(lost) * 3:
        out.append(fact(
            "time.unused", "time", "difficulty", "You lose with time still on your clock",
            f"You lost {len(lost)} of your last {len(clocked)} games over the board, and in {len(plenty)} of them "
            "you still had more than half your time left.",
            sure="clear" if len(plenty) >= 8 else "likely",
            may_mean="There is time there that you could spend on the moves that decide the game.",
            other="Some of those games may have been over early, before there was much to think about.",
            counts=[count("Lost with half your time left", len(plenty), len(lost), False)],
            how="The clock on your last move in each game, next to what you started with.",
            ask=ask("In those games, did you feel you had to move quickly?", "Yes, I felt rushed", "No, I felt fine"),
            next={"text": "Pick two moments in your next game to stop and really look.", **_PLAY}, weight=2.5))

    early = []
    for g, _ in clocked:
        spent = [(r.get("move_number") or 99, r["time_spent_seconds"]) for r in rows[g["game_id"]]
                 if isinstance(r.get("time_spent_seconds"), (int, float))]
        total = sum(s for _, s in spent)
        if total > 0 and max(m for m, _ in spent) >= 25:
            early.append(sum(s for m, s in spent if m <= 15) / total)
    if len(early) >= 10:
        middle = statistics.median(early)
        if middle >= 0.608:                        # services.behaviour_profile.CUTS, both ends
            out.append(fact(
                "time.front", "time", "noticed", "You do most of your thinking early",
                f"In your last {len(early)} longer games, most of your thinking time usually went on the first 15 moves.",
                may_mean="You may care a lot about getting a good start. It can leave you short when the game gets sharp.",
                other="Your openings may really be where the hard choices come.",
                ask=ask("Do you feel short of time at the end?", "Often", "Not really"),
                next={"text": "Once you know your first moves well, you get that time back.",
                      "label": "Your openings", "href": "/openings"}, weight=1.5))
        elif middle <= 0.391:
            out.append(fact(
                "time.back", "time", "strength", "You keep time for later",
                f"In your last {len(early)} longer games, you usually spent well under half of your thinking "
                "time on the first 15 moves.",
                may_mean="You have time left for the part of the game where it matters most.", weight=1))

    short, usual = _rates(games, rows, _short_of_time)
    if short[1] >= 40 and usual[1] >= 100:
        base = usual[0] / usual[1]
        text = (f"When your clock was nearly gone, you made a big mistake {how_often(*short)}. "
                f"The rest of the time it was {how_often(*usual)}.")
        counts = [count("With little time left", *short, False), count("The rest of the time", *usual, False)]
        if short[0] >= 5 and odds(short[0], short[1], base) < 0.05:
            out.append(fact(
                "time.short", "time", "difficulty", "A short clock changes how you play", text,
                may_mean="You may be playing on instinct there rather than looking.",
                other="Positions late in a game can also simply be harder.", counts=counts,
                how="Nearly gone means you had about a seventh of your time left, or less.",
                next={"text": "Leave yourself a little more time for the end.", **_PLAY},
                topic="time_management", weight=2.5))
        elif base * short[1] >= 3 and odds(short[0], short[1], base, at_least=False) < 0.5:
            out.append(fact(
                "time.calm", "time", "strength", "You stay steady when time is short", text,
                may_mean="Being short of time does not seem to shake you.", counts=counts,
                how="Nearly gone means you had about a seventh of your time left, or less.", weight=1.5))
    return out


# --------------------------------------------------------------------------
# 3. confidence, calculation and judgment
# --------------------------------------------------------------------------
def _reached(rows: Sequence[Row], test: Callable[[int], bool]) -> Optional[int]:
    """Where he first stood like that for two of his moves in a row."""
    got = [standing(r) for r in rows]
    for i in range(len(got) - 1):
        if got[i] is not None and got[i + 1] is not None and test(got[i]) and test(got[i + 1]):
            return i
    return None


def judgment(games: Sequence[Row], rows: Moves) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    ended = lambda g: str(g.get("termination") or "").lower()                      # noqa: E731
    stopped = [rows[g["game_id"]][-1] for g in games if user_lost(g) and ended(g).startswith("resign")
               and (after_move(rows[g["game_id"]][-1]) or -999) > -150]
    if len(stopped) >= 2:
        out.append(fact(
            "judgment.resigned", "judgment", "noticed", "You may be giving up too early",
            f"You resigned {len(stopped)} of your last {len(games)} games in positions that were not lost yet.",
            sure="wondering",
            may_mean="You might be judging your own position as worse than it is.",
            other="You may have had to leave, or something else came up. I only see the board.",
            at=stopped, ask=ask("What made you stop?", "I thought I was lost", "Something else"),
            next={"text": "Next time, ask what your opponent would still have to find.", **_PLAY}, weight=3))
    settled = [rows[g["game_id"]][-1] for g in games if user_outcome(g) == "draw"
               and any(w in ended(g) for w in ("agree", "repet"))
               and (after_move(rows[g["game_id"]][-1]) or 0) >= 150]
    if len(settled) >= 2:
        out.append(fact(
            "judgment.draws", "judgment", "noticed", "You have let better positions end in a draw",
            f"{len(settled)} of your last {len(games)} games ended in a draw while you were standing better.",
            sure="wondering", may_mean="You might not have believed you were the one who was better.",
            other="You may have been short of time, or happy with the half point.", at=settled,
            ask=ask("Did you know you were better there?", "No, I didn't", "Yes, and I was happy to draw"),
            weight=2.5))

    wrong = [r for g in games for r in rows[g["game_id"]]
             if big_mistake(r) and r.get("decision_register") == "wrong_register"]
    held = [r for r in wrong if not r.get("was_forcing")]
    hasty = [r for r in wrong if r.get("was_forcing")]
    how = "I compare your move with the strongest one in that position."
    if len(wrong) >= 10 and len(held) * 10 >= len(wrong) * 7:
        out.append(fact(
            "judgment.held_back", "judgment", "difficulty", "You go quiet when it's time to strike",
            f"I found {len(wrong)} big mistakes where you chose the wrong kind of move. In {len(held)} of them you "
            "played something quiet when a check or a capture was the strongest move.",
            may_mean="You may not be looking at the checks and captures, or you may see them and not trust them.",
            other="Those are two very different things, and the board alone can't tell me which.",
            counts=[count("Quiet when it was time to strike", len(held), len(wrong), False)], how=how, at=held,
            ask=ask("When there's a capture you're not sure about, what do you usually do?",
                    "I play it safe", "I often don't see it"),
            next={"text": "Before a quiet move, look at every check and every capture once.", **_TACTICS},
            topic="missed_tactic", weight=2.5))
    elif len(wrong) >= 10 and len(hasty) * 10 >= len(wrong) * 6:
        out.append(fact(
            "judgment.strikes_early", "judgment", "difficulty", "You strike before the position is ready",
            f"I found {len(wrong)} big mistakes where you chose the wrong kind of move. In {len(hasty)} of them you "
            "went for a check or a capture when a quiet move was stronger.",
            may_mean="You may trust the attack one move too soon.",
            other="Or you may have missed what the other side had in reply.",
            counts=[count("Struck too early", len(hasty), len(wrong), False)], how=how, at=hasty,
            ask=ask("Before a check or a capture, do you work out their answer?", "Usually", "Not always"),
            next={"text": "Before you take or check, say their best answer to yourself.", **_PLAY}, weight=2.5))
    return out


# --------------------------------------------------------------------------
# 4. how he likes to play
# --------------------------------------------------------------------------
def preferences(games: Sequence[Row], rows: Moves) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    first: Counter = Counter()
    reply: Dict[str, Counter] = {"e4": Counter(), "d4": Counter()}
    for g in games:
        r = rows[g["game_id"]][0]
        board = _board(r.get("fen_before"))
        if r.get("move_number") != 1 or board is None:
            continue
        san = str(r.get("move_san") or "").rstrip("+#")
        if r.get("color") == "white":
            if board.board_fen() == chess.STARTING_BOARD_FEN:
                first[san] += 1
        else:
            for move, square in (("e4", chess.E4), ("d4", chess.D4)):
                if board.piece_at(square) == chess.Piece(chess.PAWN, chess.WHITE):
                    reply[move][san] += 1
    parts, counts = [], []
    if sum(first.values()) >= 6:
        san, k = first.most_common(1)[0]
        n = sum(first.values())
        if k * 10 >= n * 7:
            parts.append(f"With White you opened with 1.{san} in {of(k, n)} games.")
            counts.append(count(f"1.{san} with White", k, n, True))
    for move in ("e4", "d4"):
        n = sum(reply[move].values())
        if n >= 5:
            san, k = reply[move].most_common(1)[0]
            if k * 10 >= n * 6:
                parts.append(f"With Black, against 1.{move}, you answered 1...{san} in {of(k, n)}.")
                counts.append(count(f"1...{san} against 1.{move}", k, n, True))
    if parts:
        out.append(fact(
            "preferences.openings", "preferences", "preference", "You know what you like to play",
            " ".join(parts), sure="clear",
            may_mean="Playing the same start again and again means you keep meeting the same kinds of positions, so "
                     "what you learn there pays you back.",
            counts=counts[:2], next={"text": "We can build on the openings you already play.",
                                     "label": "Your openings", "href": "/openings"}, weight=1.5))

    castled = {g["game_id"] for g in games if any(r.get("was_castle") and (r.get("move_number") or 99) <= 12
                                                  for r in rows[g["game_id"]])}
    long_enough = [g for g in games if (rows[g["game_id"]][-1].get("move_number") or 0) >= 12]
    n, k = len(long_enough), sum(g["game_id"] in castled for g in long_enough)
    if n >= 10 and k * 10 >= n * 8:
        out.append(fact(
            "preferences.castles", "preferences", "strength", "Your king gets safe early",
            f"You castled in the first 12 moves in {of(k, n)} games I looked at.", sure="clear",
            may_mean="It looks like a habit you don't have to think about any more, and that is worth a lot.",
            counts=[count("Castled early", k, n, True)], topic="king_safety", weight=1))
    elif n >= 10 and k * 10 <= n * 4:
        out.append(fact(
            "preferences.king_waits", "preferences", "noticed", "Your king often waits in the middle",
            f"You castled in the first 12 moves in {of(k, n)} games I looked at.", sure="clear",
            may_mean="You may prefer to keep your options open, or other moves may feel more urgent.",
            other="Staying in the middle is sometimes right, so I would look at it game by game.",
            counts=[count("Castled early", k, n, True)],
            at=[next(r for r in rows[g["game_id"]] if (r.get("move_number") or 0) >= 12) for g in long_enough
                if g["game_id"] not in castled and user_lost(g)],
            ask=ask("Do you leave the king there on purpose?", "Yes, on purpose", "I forget about it"),
            topic="king_safety", weight=2))

    off: List[bool] = []
    on: List[bool] = []
    for g in games:
        row = next((r for r in rows[g["game_id"]] if (r.get("move_number") or 0) >= 20), None)
        board = _board(row.get("fen_before")) if row else None
        if board is not None and user_outcome(g) != "unknown":
            (on if board.queens else off).append(user_won(g))
    if len(off) >= 8 and len(on) >= 8 and abs(sum(off) / len(off) - sum(on) / len(on)) >= 0.25:
        gone = sum(off) / len(off) > sum(on) / len(on)
        better, worse = (off, on) if gone else (on, off)
        out.append(fact(
            "preferences.queens", "preferences", "preference",
            "You do better once the queens are off" if gone else "You do better with the queens on",
            f"You won {of(sum(better), len(better))} games where the queens were {'gone' if gone else 'still there'} by "
            f"move 20, and {of(sum(worse), len(worse))} where they were {'still there' if gone else 'gone'}.",
            sure="wondering",
            may_mean=("Calmer positions may suit you." if gone
                      else "You may be at your best when there is something to attack with."),
            other="It could be chance, or the queens may come off in games you were already "
                  + ("winning." if gone else "losing."),
            counts=[count("Queens off", sum(off), len(off), True), count("Queens on", sum(on), len(on), True)],
            ask=ask("Which do you enjoy more?", "Queens off" if gone else "Queens on",
                    "Queens on" if gone else "Queens off"), weight=1.5))
    return out


def style(lines: Sequence[Mapping[str, str]], facts: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """What the "How you play" card used to say (services.behaviour_profile), as one insight.

    A line is left out where the page already says it from his own games, or
    says the opposite.
    """
    ids = {f["id"] for f in facts}
    covered = {"clock_front_loaded": {"time.front", "time.back", "time.unused"},
               "throws_away_won_games": {"situation.winning"},
               "plays_on_when_lost": {"judgment.resigned", "situation.losing"},
               "moves_fast": {"thinking.quick"}}
    said = [str(line["sentence"]) for line in lines if not covered.get(line["trait"], set()) & ids]
    if not said:
        return []
    return [fact("preferences.style", "preferences", "preference", "The way you go about a game", " ".join(said),
                 sure="clear", may_mean="I don't see that as good or bad. It may tell us which positions suit you.",
                 ask=ask("Does that sound like you?", "Yes, that's me", "No, not really"), weight=1.8)]


# --------------------------------------------------------------------------
# 5. situations
# --------------------------------------------------------------------------
def _score(games: Sequence[Row]) -> Tuple[int, int]:
    known = [g for g in games if user_outcome(g) != "unknown"]
    return sum(user_won(g) for g in known), len(known)


def _gap(game: Row) -> Optional[int]:
    """His rating minus his opponent's, in that game."""
    white, black = game.get("white_rating"), game.get("black_rating")
    if isinstance(white, (int, float)) and isinstance(black, (int, float)):
        return int(white - black if game.get("user_color") == "white" else black - white)
    mine, theirs = game.get("user_rating"), game.get("opponent_rating")
    if isinstance(mine, (int, float)) and isinstance(theirs, (int, float)):
        return int(mine - theirs)
    return None


def _card(key: str, title: str, text: str, *, part: Optional[int] = None, whole: Optional[int] = None,
          label: str = "won", usual: Optional[Sequence[int]] = None, usual_label: Optional[str] = None,
          tone: str = "neutral", may_mean: Optional[str] = None, at: Sequence[Row] = (),
          weight: float = 1.0) -> Dict[str, Any]:
    return {"key": key, "title": title, "what_i_see": text, "what_it_may_mean": may_mean, "part": part,
            "whole": whole, "part_label": label if whole else None,
            "usual_part": usual[0] if usual else None, "usual_whole": usual[1] if usual else None,
            "usual_label": usual_label if usual else None, "tone": tone, "at": list(at), "weight": weight}


def situations(games: Sequence[Row], rows: Moves, listed: Sequence[Row]) -> List[Dict[str, Any]]:
    """`games` have their moves; `listed` is the longer list of results."""
    out: List[Dict[str, Any]] = []
    n_games = len(games)

    ahead = [g for g in games if user_outcome(g) != "unknown"
             and _reached(rows[g["game_id"]], lambda s: s >= AHEAD) is not None]
    won, n = _score(ahead)
    if n >= 6:
        good = won * 100 >= n * 71                              # behaviour_profile.CUTS, both ends
        watch = won * 100 <= n * 62 and n - won >= 3
        at = []
        for g in ahead:
            if not user_won(g):
                at += [r for r in rows[g["game_id"]] if big_mistake(r) and (standing(r) or 0) >= AHEAD][-1:]
        out.append(_card(
            "winning", "When you are winning",
            f"You were clearly ahead in {n} of your last {n_games} games and won {of(won, n)}.",
            part=won, whole=n, tone="good" if good else "watch" if watch else "neutral", at=at,
            may_mean=("When you get on top, you tend to finish." if good else
                      "You may relax once you are ahead, or you may stop looking at what they want. I don't know "
                      "which yet." if watch else None), weight=3 if watch else 2))

    behind = [g for g in games if user_outcome(g) != "unknown"
              and _reached(rows[g["game_id"]], lambda s: s <= BEHIND) is not None]
    saved, n = [g for g in behind if not user_lost(g)], len(behind)
    if n >= 6:
        good = len(saved) * 4 >= n
        out.append(_card(
            "losing", "When you are losing",
            f"You were clearly behind in {n} of your last {n_games} games"
            + (f" and still saved {len(saved)} of them." if saved else ", and none of those came back."),
            part=len(saved), whole=n, label="saved", tone="good" if good else "neutral",
            may_mean="You seem to keep looking for chances when it would be easy to stop." if good else None, weight=2))

    soon, usual = [0, 0], [0, 0]
    for g in games:
        since = 99
        for r in rows[g["game_id"]]:
            stood = standing(r)
            if stood is not None and stood > BEHIND and (r.get("move_number") or 0) > OPENING_OVER:
                side = soon if since <= 3 else usual
                side[0] += big_mistake(r)
                side[1] += 1
            since = 1 if big_mistake(r) else since + 1
    if soon[1] >= 40 and usual[1] >= 100:
        worse = soon[0] >= 5 and odds(soon[0], soon[1], usual[0] / usual[1]) < 0.05
        out.append(_card(
            "after_a_mistake", "After a mistake",
            f"In the three moves after a big mistake, {how_often(*soon)} was another one. The rest of the time it was "
            f"{how_often(*usual)}." if soon[0] else
            "In the three moves after a big mistake, I did not see you make another one.",
            part=soon[0], whole=soon[1], label="another big mistake", usual=usual, usual_label="the rest of the time",
            tone="watch" if worse else "neutral",
            may_mean=("It may take you a move or two to settle. The position is often harder then too." if worse else
                      "I looked for one mistake leading to the next and did not find it. You seem to settle."),
            weight=2.5 if worse else 1.5))

    gaps = [(g, _gap(g)) for g in listed]
    hi = _score([g for g, d in gaps if d is not None and d <= -50])
    lo = _score([g for g, d in gaps if d is not None and d >= 50])
    both = hi[1] >= 8 and lo[1] >= 8
    if hi[1] >= 8:
        good = hi[0] * 5 >= hi[1] * 2
        out.append(_card(
            "stronger_opponents", "Against stronger players",
            f"You won {of(hi[0], hi[1])} games against players rated above you.", part=hi[0], whole=hi[1],
            usual=lo if both else None, usual_label="against lower-rated players", tone="good" if good else "neutral",
            may_mean="You don't seem to be put off by the number next to their name." if good else None, weight=1.5))
    if lo[1] >= 8:
        odd = both and lo[0] / lo[1] <= hi[0] / hi[1]
        out.append(_card(
            "weaker_opponents", "Against lower-rated players",
            f"You won {of(lo[0], lo[1])} games against players rated below you"
            + (f", and {of(hi[0], hi[1])} against players rated above you." if odd else "."),
            part=lo[0], whole=lo[1], usual=hi if both else None, usual_label="against higher-rated players",
            tone="watch" if odd else "neutral",
            may_mean=("That is not what people expect. You might take more care against stronger players, or you might "
                      "try new things against the others. Results alone can't tell me." if odd else None),
            weight=2.5 if odd else 1))

    seen: Dict[str, List[Row]] = defaultdict(list)
    for g in games:
        r = next((r for r in rows[g["game_id"]] if r.get("move_number") == 5), None)
        if r and r.get("fen_before"):
            seen[" ".join(str(r["fen_before"]).split()[:2])].append(g)
    k = _score([g for gs in seen.values() if len(gs) >= 4 for g in gs])
    f = _score([g for gs in seen.values() if len(gs) == 1 for g in gs])
    if k[1] >= 8 and f[1] >= 8:
        gap = k[0] / k[1] - f[0] / f[1]
        mine, theirs = (k, f) if gap >= 0 else (f, k)
        out.append(_card(
            "familiar_openings" if gap >= 0 else "new_openings",
            "In openings you know" if gap >= 0 else "In new openings",
            f"You won {of(k[0], k[1])} games that started the way yours often do, and {of(f[0], f[1])} that went "
            "somewhere I hadn't seen you before.", part=mine[0], whole=mine[1], usual=theirs,
            usual_label="in new openings" if gap >= 0 else "in openings you know",
            tone="good" if abs(gap) >= 0.2 else "neutral",
            may_mean=("Knowing the start of the game may help you in the rest of it." if gap >= 0.2 else
                      "You seem to cope well when you have to think for yourself from the start." if gap <= -0.2
                      else None), weight=2 if abs(gap) >= 0.2 else 1))

    def crowded(r: Row, _: Any) -> Optional[bool]:
        board = _board(r.get("fen_before"))
        takes = sum(1 for _ in board.generate_legal_captures()) if board is not None else 2
        return True if takes >= 4 else False if takes <= 1 else None

    busy, calm = _rates(games, rows, crowded)
    if busy[1] >= 100 and calm[1] >= 100 and busy[0] + calm[0] >= 10:
        p, q = busy[0] / busy[1], calm[0] / calm[1]
        notable = (odds(busy[0], busy[1], q) if p >= q else odds(calm[0], calm[1], p)) < 0.05
        mine, theirs = (busy, calm) if p >= q else (calm, busy)
        out.append(_card(
            "complicated" if p >= q else "quiet", "In busy positions" if p >= q else "In quiet positions",
            f"With lots of captures on the board, {how_often(*busy)} was a big mistake. When it was quiet, it was "
            f"{how_often(*calm)}.", part=mine[0], whole=mine[1], label="big mistakes", usual=theirs,
            usual_label="when it was quiet" if p >= q else "when it was busy", tone="watch" if notable else "neutral",
            may_mean=(("Keeping track of everything at once may be the hard part. Most players find that." if p >= q else
                       "When nothing is happening you may be a little less alert.") if notable else
                      "It doesn't seem to make much difference to you."), weight=2 if notable else 1))
    return out


# --------------------------------------------------------------------------
# strengths, with the move that shows them
# --------------------------------------------------------------------------
def _exchange(board: chess.Board, square: int) -> int:
    """Material, in points, the side to move wins by taking on `square`."""
    from services.destination_safety_detector import _exact_exchange_gain

    return _exact_exchange_gain(board, square) // 100


def _men(board: chess.Board, colour: bool) -> int:
    return sum(_WORTH[p.piece_type] for p in board.piece_map().values() if p.color == colour)


def _moved(row: Row) -> Optional[Tuple[chess.Board, chess.Move, chess.Board]]:
    """(board before, his move, board after), or None if that is not a legal move."""
    board = _board(row.get("fen_before"))
    try:
        move = chess.Move.from_uci(str(row.get("move_uci") or ""))
    except ValueError:
        return None
    if board is None or move not in board.legal_moves:
        return None
    after = board.copy(stack=False)
    after.push(move)
    return board, move, after


def _sound(row: Row) -> bool:
    return (isinstance(row.get("cp_loss"), (int, float)) and row["cp_loss"] <= 20
            and standing(row) is not None)


def took_for_free(row: Row) -> Optional[str]:
    """He took something worth a piece, and it could not be taken back for as much."""
    got = _moved(row)
    if not got or not _sound(row):
        return None
    board, move, after = got
    victim = board.piece_at(move.to_square)
    if victim is None or victim.piece_type not in _PIECES or move.promotion:
        return None
    if any(m.promotion and m.to_square == move.to_square for m in after.legal_moves):
        return None
    if _WORTH[victim.piece_type] - _exchange(after, move.to_square) < 2:
        return None
    return (f"You took the {chess.piece_name(victim.piece_type)} on {chess.square_name(move.to_square)} and came out "
            "ahead.")


def left_on_purpose(row: Row) -> Optional[str]:
    """A piece went where it could be taken, and taking it did not work.

    Three things have to hold together: the exchange really loses material,
    the engine still calls the move as good as anything, and he still stands
    better although he is not ahead in material. If he was simply a queen up,
    losing a bishop "worked" too, and praising that would be wrong.
    """
    from services.destination_safety_detector import grade_destination_safety_candidate

    got = _moved(row)
    if not got or not _sound(row) or row["cp_loss"] > 10:
        return None
    board, move, after = got
    if not 100 <= (after_move(row) or 0) < CLAMP:
        return None
    grade = grade_destination_safety_candidate(board.fen(), move.uci())
    if grade.get("status") != "fail" or not grade.get("proofs_agree"):
        return None
    victim = board.piece_at(move.to_square)
    if victim is not None and victim.piece_type in _PIECES:      # a trade: of course they take back
        return None
    if _men(after, board.turn) - _men(after, not board.turn) > 1:
        return None
    return (f"Your {chess.piece_name(board.piece_at(move.from_square).piece_type)} on "
            f"{chess.square_name(move.to_square)} could be taken, but taking it would not have worked for your opponent.")


def saved_a_piece(row: Row) -> Optional[str]:
    """One of his pieces was about to be won. He moved it, and nothing hangs now."""
    got = _moved(row)
    if not got or not _sound(row):
        return None
    board, move, after = got
    piece = board.piece_at(move.from_square)
    if piece is None or piece.piece_type not in _PIECES or board.is_check() or board.is_capture(move):
        return None
    theirs = board.copy(stack=False)
    theirs.push(chess.Move.null())
    if _exchange(theirs, move.from_square) < 2:
        return None
    if any(_exchange(after, sq) >= 2 for sq, p in after.piece_map().items()
           if p.color == board.turn and p.piece_type in _PIECES):
        return None
    return (f"Your {chess.piece_name(piece.piece_type)} on {chess.square_name(move.from_square)} was about to be taken. "
            "You moved it, and nothing else was loose.")


# kind -> (headline when it keeps happening, when it happened once or twice, why, what we do with it)
_STRENGTH = {
    "left": ("You know when a piece can stay where it is", "You put a piece where it could be taken, and it was right",
             "It is easy to rule a move like that out. Taking the piece would not have worked, so it was strong, not "
             "careless.",
             "That is a good eye. I'd like to give you more positions where the safe-looking move is not the best one."),
    "saved": ("You see it when they attack something", "You saw what was coming",
              "Your opponent's move carried a threat. You dealt with it before getting on with your own plan.",
              "We can use that same look in harder positions."),
    "took": ("You take what they leave", "You took what they left",
             "A loose piece only helps you if you notice it. You noticed, and you checked that you could keep it.",
             "So we can spend our time on the harder part, which is making something loose in the first place."),
}


ONCE = {f"strength.{k}": _STRENGTH[k][1] for k in ("left", "saved")}


def good_moves(games: Sequence[Row], rows: Moves) -> List[Dict[str, Any]]:
    """Strengths his moves show. Three games or more makes one "recurring"."""
    looked = list(games[:40])
    found: Dict[str, List[Tuple[Row, str]]] = defaultdict(list)
    for g in looked:
        used: set = set()
        for r in rows[g["game_id"]]:
            if (r.get("move_number") or 0) <= 6 or not _sound(r) or abs(standing(r) or 0) >= CLAMP:
                continue
            for kind, test in (("left", left_on_purpose), ("took", took_for_free), ("saved", saved_a_piece)):
                if kind not in used:
                    text = test(r)
                    if text:
                        used.add(kind)
                        found[kind].append((r, text))
                        break
    out = []
    for kind in ("left", "saved", "took"):
        hits = found.get(kind) or []
        again = len(hits) >= 3
        if not hits or (kind == "took" and not again):      # one free piece is not worth a card
            continue
        always, once, why, use = _STRENGTH[kind]
        out.append({
            "id": f"strength.{kind}", "kind": "recurring" if again else "moment",
            "headline": always if again else once, "why_it_was_good": why, "how_we_use_it": use if again else None,
            "text": f"I saw this in {len(hits)} of your last {len(looked)} games." if again else hits[0][1],
            "at": hits[:3]})
    return out


# --------------------------------------------------------------------------
# charts
# --------------------------------------------------------------------------
def _safe_chance(r: Row) -> bool:
    return (r.get("destination_safety_exact") or {}).get("eligible") is True


def _safe_missed(r: Row) -> bool:
    return (r.get("destination_safety_exact") or {}).get("fires") is True


_CHARTS = (
    ("piece_safety", "Keeping your pieces safe", "safe", "kept your pieces safe", _safe_chance, _safe_missed,
     "Every time you put a knight, bishop, rook or queen where your opponent could take it, I look at whether taking "
     "it would really have cost you. Safe means it would not."),
    ("threats", "Answering threats", "answered well", "answered a threat well",
     lambda r: r.get("responded_to_threat") is True or r.get("ignored_opponent_threat") is True,
     lambda r: r.get("ignored_opponent_threat") is True,
     "Every time your opponent's move attacked something, I look at whether your next move was a good one."),
)


def charts(games: Sequence[Row], rows: Moves) -> List[Dict[str, Any]]:
    """Lately against the games before that. The two never overlap."""
    out = []
    for key, title, label, verb, chance, missed, details in _CHARTS:
        bars = []
        for name, some in (("before", games[RECENT:]), ("recent", games[:RECENT])):
            took = [r for g in some for r in rows[g["game_id"]] if chance(r)]
            if not took:
                continue
            bars.append({"key": name, "part": sum(not missed(r) for r in took), "whole": len(took), "games": len(some),
                         "label": (f"Your last {games_word(len(some))}" if name == "recent"
                                   else f"The {games_word(len(some))} before")})
        if not bars or bars[-1]["key"] != "recent" or sum(b["whole"] for b in bars) < 20:
            continue
        now = bars[-1]
        out.append({"key": key, "title": title, "good_label": label, "bars": bars,
                    "too_few": len(bars) < 2 or min(b["whole"] for b in bars) < 20,
                    "what_it_says": f"You {verb} {now['part']} of {now['whole']} times in your last "
                                    f"{games_word(now['games'])}.",
                    "details": details})
    return out


# --------------------------------------------------------------------------
# one board, checked
# --------------------------------------------------------------------------
def _mates(board: chess.Board) -> bool:
    for move in board.legal_moves:
        board.push(move)
        mate = board.is_checkmate()
        board.pop()
        if mate:
            return True
    return False


def loose_piece(row: Row) -> Optional[Tuple[chess.Move, str]]:
    """(their capture, the sentence) when the piece he moved could really be won.

    Never on geometry alone. The stored fact already requires the engine's own
    reply to be that capture and the move to have cost him: with a check, a
    bigger capture or a mate in hand, the engine would not have taken. Here the
    board has to agree as well, and he must not still be standing well.
    """
    from services.destination_safety_detector import grade_destination_safety_candidate

    seen, got, left = row.get("destination_safety_exact") or {}, _moved(row), after_move(row)
    if not got or seen.get("fires") is not True or left is None or left >= 150:
        return None
    board, move, after = got
    if grade_destination_safety_candidate(board.fen(), move.uci()).get("status") != "fail":
        return None
    try:
        reply = chess.Move.from_uci(str(seen.get("opponent_reply_uci") or ""))
    except ValueError:
        return None
    if reply not in after.legal_moves or reply.to_square != move.to_square:
        return None
    taker, then = after.piece_at(reply.from_square), after.copy(stack=False)
    then.push(reply)
    if _mates(then):
        return None
    name = chess.piece_name(board.piece_at(move.from_square).piece_type)
    return reply, (f"After {board.san(move)}, your {name} on {chess.square_name(move.to_square)} could be taken by the "
                   f"{chess.piece_name(taker.piece_type)}.")


def replay_to(pgn: Any, row: Row, moves: int = 5) -> List[Dict[str, Any]]:
    """The moves up to and including this one, or [] unless the game really
    reaches that position."""
    got = _moved(row)
    if not got or not pgn:
        return []
    try:
        game = chess.pgn.read_game(io.StringIO(str(pgn)))
        if game is None:
            return []
        board = game.board()
    except (ValueError, AssertionError):
        return []
    wanted, frames = got[0].fen().split()[:2], []
    for move in game.mainline_moves():
        here, turn, san = board.fen().split()[:2], board.turn, board.san(move)
        board.push(move)
        last = here == wanted and move == got[1]
        frames.append({"fen": board.fen(), "san": san, "uci": move.uci(),
                       "by": "you" if turn == got[0].turn else "opponent", "key": last})
        if last:
            return frames[-moves:]
    return []


def example(row: Row, game: Optional[Row], *, text: Optional[str] = None, good: bool = False,
            better_san: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """The contract's `Example`, or None when the stored move is not on the board."""
    from services.progress_student import _day, _game_link, _when

    got = _moved(row)
    if not got:
        return None
    board, move, after = got
    reply = better = None
    if not good:
        loose = loose_piece(row)
        if loose:
            reply, text = loose
        try:
            best = board.parse_san(str(better_san)) if better_san else None
        except ValueError:
            best = None
        if best is not None and best != move:
            better = {"san": board.san(best), "uci": best.uci()}
    return {"fen": board.fen(), "orientation": "white" if board.turn else "black",
            "played": {"san": board.san(move), "uci": move.uci()}, "better": better,
            "reply": {"san": after.san(reply), "uci": reply.uci()} if reply else None,
            "replay": replay_to((game or {}).get("pgn"), row),
            "text": text or f"You played {board.san(move)} here. This is one of the moments I mean.", "good": good,
            "when": _day(_when((game or {}).get("played_at_utc"))),
            "href": _game_link(row.get("game_id"), row.get("move_number"))}
