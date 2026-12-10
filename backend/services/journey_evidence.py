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


def still_all_right(rows: Sequence[Row], floor: float = -150) -> bool:
    """Was he no worse than `floor` after his last move? False when unknown.

    Never write `after_move(...) or SOMETHING`: a dead level game stands at 0,
    and `0 or -300` is -300, so every level game came out as whatever the
    fallback said. A missing score and a level score are different answers.
    """
    got = after_move(rows[-1]) if rows else None
    return got is not None and got > floor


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


# What the coach says where something is worth a look and nothing explains it.
WONDER = "I'm not sure why. Shall we look at one together?"

_PLAY = {"label": "Play with your coach", "href": "/play-with-coach"}
_TACTICS = {"label": "Practise this", "href": "/training/pattern/missed_tactic"}


# --------------------------------------------------------------------------
# is it him, or is it the position?
#
# Students go wrong more often when they are behind, short of time, just after
# a mistake, or in a crowded position; so does everybody, because those
# positions are harder. So what happened there is told as it happened, with a
# game to look at, and never as a difference between one kind of position and
# another. Where it is interesting and not explained, the coach asks.
# --------------------------------------------------------------------------
CLEAR = 2.33                # one in a hundred, by luck
CLEAR_GAMES = 2.0           # whole games come slower than moves


def _crowd(row: Row) -> int:
    """How many captures there are to think about: 0 few, 1 some, 2 many."""
    board = _board(row.get("fen_before"))
    takes = sum(1 for _ in board.generate_legal_captures()) if board is not None else 0
    return 0 if takes <= 1 else 1 if takes <= 3 else 2


def like_for_like(moves: Sequence[Tuple[Any, bool, bool]]) -> Tuple[float, float]:
    """(how sure, how many times as often) for moves of (kind, in the group, went wrong).

    Each move is only ever set against moves of its own kind (Mantel-Haenszel),
    so a group that just gets the harder positions does not look worse for it.
    """
    kinds: Dict[Any, List[int]] = defaultdict(lambda: [0, 0, 0, 0])
    for kind, inside, wrong in moves:
        kinds[kind][(0 if inside else 2) + (0 if wrong else 1)] += 1
    seen = expected = spread = top = bottom = 0.0
    for a, b, c, d in kinds.values():
        n = a + b + c + d
        if n < 2 or not (a + b) or not (c + d):
            continue
        seen += a
        expected += (a + b) * (a + c) / n
        spread += (a + b) * (c + d) * (a + c) * (b + d) / (n * n * (n - 1))
        top += a * (c + d) / n
        bottom += c * (a + b) / n
    if spread <= 0:
        return 0.0, 1.0
    return (seen - expected) / math.sqrt(spread), top / bottom if bottom else math.inf


def _gap(game: Row) -> Optional[int]:
    """His rating minus his opponent's, in that game."""
    white, black = game.get("white_rating"), game.get("black_rating")
    if isinstance(white, (int, float)) and isinstance(black, (int, float)):
        return int(white - black if game.get("user_color") == "white" else black - white)
    mine, theirs = game.get("user_rating"), game.get("opponent_rating")
    if isinstance(mine, (int, float)) and isinstance(theirs, (int, float)):
        return int(mine - theirs)
    return None


def _surprise(games: Sequence[Row]) -> List[Tuple[float, float]]:
    """(how much better than the two ratings say he did, how far luck moves it), a game."""
    out = []
    for g in games:
        gap, got = _gap(g), {"win": 1.0, "draw": 0.5, "loss": 0.0}.get(user_outcome(g))
        if gap is None or got is None:
            continue
        fair = 1 / (1 + 10 ** (-(gap + (35 if g.get("user_color") == "white" else -35)) / 400))
        out.append((got - fair, fair * (1 - fair)))
    return out


def games_apart(some: Sequence[Row], others: Sequence[Row]) -> float:
    """How sure it is that he does better in `some` games than in `others`,
    once who he was playing and which colour he had are taken out of it."""
    a, b = _surprise(some), _surprise(others)
    if len(a) < 8 or len(b) < 8:
        return 0.0
    mean = [sum(x for x, _ in s) / len(s) for s in (a, b)]
    return (mean[0] - mean[1]) / math.sqrt(sum(sum(v for _, v in s) / len(s) ** 2 for s in (a, b)))


# --------------------------------------------------------------------------
# 1. thinking habits and attention
# --------------------------------------------------------------------------
def _paced(games: Sequence[Row], rows: Moves) -> List[Tuple[Row, bool, Any]]:
    """(move, was it much quicker than he usually plays in that game?, the kind of
    position), leaving out the opening and positions already lost."""
    out: List[Tuple[Row, bool, Any]] = []
    for g in games:
        mine = [r for r in rows[g["game_id"]] if isinstance(r.get("time_spent_seconds"), (int, float))
                and (r.get("move_number") or 0) > OPENING_OVER]
        if len(mine) < 8:
            continue
        usual = statistics.median(r["time_spent_seconds"] for r in mine)
        if usual < 2:                     # everything is quick here, so quick says nothing
            continue
        clock = _clock(rows[g["game_id"]])
        for r in mine:
            stood = standing(r)
            if stood is None or stood <= BEHIND:
                continue
            left = r.get("time_left_seconds")
            short = bool(clock and isinstance(left, (int, float)) and left <= 0.15 * clock[0])
            out.append((r, r["time_spent_seconds"] <= QUICK * usual,
                        (-1 if stood < -75 else 1 if stood > 75 else 0, _crowd(r), short)))
    return out


def thinking(games: Sequence[Row], rows: Moves) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    paced = [(r, quick, kind, big_mistake(r)) for r, quick, kind in _paced(games, rows)]
    quick_all, slow_all = sum(q for _, q, _, _ in paced), sum(not q for _, q, _, _ in paced)
    quick_bad = sum(q and bad for _, q, _, bad in paced)
    slow_bad = sum(bad and not q for _, q, _, bad in paced)
    if quick_bad >= 5 and quick_all >= 30 and slow_bad >= 5 and slow_all >= 30:
        sure, as_often = like_for_like([(kind, quick, bad) for _, quick, kind, bad in paced])
        bare = quick_bad * slow_all / (slow_bad * quick_all)
        if sure >= CLEAR and as_often >= 1.4 and bare >= 1.4:
            n_games = len({r["game_id"] for r, _, _, _ in paced})
            out.append(fact(
                "thinking.quick", "thinking", "difficulty", "Your quick moves go wrong more often",
                f"When you play much faster than you usually do, {how_often(quick_bad, quick_all)} is a big mistake. "
                f"When you take your usual time, it is {how_often(slow_bad, slow_all)}.",
                sure="likely" if sure >= 3 else "wondering",
                may_mean="It looks like you see more when you give yourself the time.",
                other="Some of those may have been positions that simply felt familiar. I can't tell that from "
                      "the board.",
                counts=[count("Big mistakes on quick moves", quick_bad, quick_all, False),
                        count("When you take your time", slow_bad, slow_all, False)],
                how=f"Your last {n_games} games with a clock, after the opening. Quick means less than half the time "
                    "you usually take in that game. I only set a quick move against slower ones from the same kind of "
                    "position, so this is not just the hard positions.",
                at=[r for r, quick, _, bad in paced if quick and bad],
                ask=ask("Were you in a hurry on those, or did the move feel obvious?",
                        "I was rushing", "It felt obvious"),
                next={"text": "When a move feels obvious, give it one more look before you play it.", **_PLAY},
                weight=3))
        elif as_often >= 1.3 and bare >= 1.3:          # it could still be luck, so it is a question
            out.append(fact(
                "thinking.quick", "thinking", "noticed", "Do your quick moves go wrong more often?",
                f"When you play much faster than you usually do, {how_often(quick_bad, quick_all)} is a big mistake. "
                f"When you take your usual time, it is {how_often(slow_bad, slow_all)}.",
                sure="wondering", may_mean="That could still be luck. Shall we look at one together?",
                counts=[count("Big mistakes on quick moves", quick_bad, quick_all, False),
                        count("When you take your time", slow_bad, slow_all, False)],
                at=[r for r, quick, _, bad in paced if quick and bad],
                ask=ask("Were you in a hurry on those, or did the move feel obvious?",
                        "I was rushing", "It felt obvious"), weight=2))

    # "More than most players" needs the comparison. What he did does not.
    from services.player_behaviour_reading import MIN_CHANCES, PEER_RATES, window_games

    key = "axis:punished_their_mistake"
    last = games[:window_games(key)]
    good = [r for g in last for r in rows[g["game_id"]] if r.get("punished_opponent_blunder")]
    let_off = [r for g in last for r in rows[g["game_id"]] if r.get("missed_opponent_blunder")]
    n = len(good) + len(let_off)
    most = max([PEER_RATES[key]["pooled"], *PEER_RATES[key]["bands"].values()])
    if n >= MIN_CHANCES and odds(len(let_off), n, most) < 0.05:
        out.append(fact(
            "thinking.lets_off", "thinking", "difficulty", "Their mistakes often go past you",
            f"Your opponents made {n} big mistakes in your last {len(last)} games, and after {len(let_off)} of them "
            "your next move let them off. Everybody misses some. You miss more than most players do.",
            may_mean="You may be busy with your own plan at the moment they give you something.",
            other="Some of those chances were hard for anybody to see.",
            counts=[count("Chances that got away", len(let_off), n, False)],
            how="A big mistake is a move that gives a lot away.", at=let_off,
            ask=ask("After your opponent moves, do you look at what changed before going on with your plan?",
                    "Most of the time", "Not really"),
            next={"text": "After each of their moves, ask what it stopped protecting.", **_TACTICS},
            topic="missed_tactic", weight=2.5))
    elif len(good) >= 3 and len(good) * 2 > n:
        out.append(fact(
            "thinking.punishes", "thinking", "strength", "You notice when they slip",
            f"Your opponents made {n} big mistakes in your last {len(last)} games, and you answered {len(good)} of "
            "them with a good move.",
            sure="clear" if len(good) >= 12 else "likely",
            may_mean="You seem to pay attention to what the other side does, and that is hard to teach.",
            counts=[count("Good answers to their mistakes", len(good), n, True)],
            how="A big mistake is a move that gives a lot away. A good answer keeps what they gave you.",
            at=[shown(r, took_for_free(r) or f"Your opponent had just slipped, and you answered with {r['move_san']}.")
                for r in good if _fine(r) and ((r.get("move_number") or 0) > 6 or took_for_free(r))], weight=2))
    elif n >= 12 and len(let_off) * 2 >= n:
        out.append(fact(
            "thinking.lets_off", "thinking", "noticed", "Some of their mistakes go past you",
            f"Your opponents made {n} big mistakes in your last {len(last)} games, and after {len(let_off)} of them "
            "your next move let them off.", sure="wondering", may_mean=WONDER,
            other="Some of those chances were hard for anybody to see.",
            counts=[count("Chances that got away", len(let_off), n, False)],
            how="A big mistake is a move that gives a lot away.", at=let_off,
            ask=ask("After your opponent moves, do you look at what changed before going on with your plan?",
                    "Most of the time", "Not really"), topic="missed_tactic", weight=2))
    return out


# --------------------------------------------------------------------------
# 2. time
# --------------------------------------------------------------------------
def _clock(rows: Sequence[Row]) -> Optional[Tuple[float, float]]:
    """(the clock he started with, what was left at his last move)"""
    left = [r["time_left_seconds"] for r in rows if isinstance(r.get("time_left_seconds"), (int, float))]
    return (max(left), left[-1]) if len(left) >= 8 and max(left) >= 60 else None


def time_use(games: Sequence[Row], rows: Moves) -> List[Dict[str, Any]]:
    """Only the clock itself. A game lost on time that was lost on the board
    anyway was not taken by the clock, so it is left out."""
    lost = [g for g in games if user_lost(g)]
    fine = [g for g in lost if lost_on_time(g) and still_all_right(rows[g["game_id"]])]
    if len(fine) >= 3 and len(fine) * 6 >= len(lost):
        return [fact(
            "time.flag", "time", "difficulty", "The clock is taking games from you",
            f"You lost {len(lost)} of your last {len(games)} games. In {len(fine)} of those {len(lost)} your time ran "
            "out while you were still all right on the board.",
            sure="clear" if len(fine) >= 5 else "likely",
            may_mean="Some of your time may be going into moves that don't need it.",
            other="It could also be that the games you play are a little too short for how carefully you think.",
            counts=[count("Lost games the clock took", len(fine), len(lost), False)],
            at=[rows[g["game_id"]][-1] for g in fine],
            ask=ask("When your time runs low, do you know where it went?", "Yes, on a few hard moves", "No idea"),
            next={"text": "Try one game with a longer clock and see if it feels different.", **_PLAY},
            topic="time_management", weight=3)]
    if len(fine) >= 2:
        return [fact(
            "time.flag", "time", "noticed", "The clock got you in a few games",
            f"In {len(fine)} of the games you lost, your time ran out while you were still all right on the board.",
            sure="wondering", may_mean=WONDER, at=[rows[g["game_id"]][-1] for g in fine],
            ask=ask("When your time runs low, do you know where it went?", "Yes, on a few hard moves", "No idea"),
            topic="time_management", weight=2)]
    over_the_board = [(g, c) for g, c in ((g, _clock(rows[g["game_id"]])) for g in lost if not lost_on_time(g)) if c]
    plenty = [g for g, (start, end) in over_the_board if end >= start / 2]
    if len(over_the_board) >= 6 and len(plenty) * 5 >= len(over_the_board) * 3:
        return [fact(
            "time.unused", "time", "noticed", "There was time left on your clock",
            f"You lost {len(over_the_board)} games over the board, and in {len(plenty)} of them you still had more "
            "than half your time left.", sure="wondering",
            may_mean="That may not matter at all. I'd like to know how those games felt.",
            at=[r for g in plenty for r in [r for r in rows[g["game_id"]] if big_mistake(r)][-1:]],
            ask=ask("In those games, did you feel you had to move quickly?", "Yes, I felt rushed", "No, I felt fine"),
            weight=2)]
    return []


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
    """Not here, on purpose: "you resigned in a position that was not lost" and
    "you drew while standing better".

    Both need the score of the FINAL position, and nothing stores it. The
    nearest stored score is the one after his last MOVE, and he resigns or
    shakes hands after his opponent has answered it -- usually the very move
    that decided him. So that score is a ply early, and reading it as the
    position he gave up in told him something nobody had worked out. Dropped
    2026-12-10. To bring it back, score the last position in the background
    refresh and say nothing on a first visit.
    """
    out: List[Dict[str, Any]] = []

    saved = _saved(games, rows)
    # No "unless he resigns a lot" guard: the only measure we had of that was
    # the ply-early score above. This stands on the board and the result.
    if len(saved) >= 3:
        out.append(fact(
            "judgment.keeps_playing", "judgment", "strength", "You keep playing when the game has gone against you",
            f"You were clearly behind in {len(saved)} of these games, and you still didn't lose them.",
            may_mean="It would have been easy to stop trying, and you went on looking for a chance.",
            at=[r for g in saved for r in [_behind(g, rows)] if r], weight=2.6))

    wrong = [r for g in games for r in rows[g["game_id"]]
             if big_mistake(r) and r.get("decision_register") == "wrong_register"]
    held = [r for r in wrong if not r.get("was_forcing")]
    hasty = [r for r in wrong if r.get("was_forcing")]
    if len(held) >= 5 and len(held) * 10 >= len(wrong) * 7:
        out.append(fact(
            "judgment.held_back", "judgment", "noticed", "Do you look at the checks and captures?",
            f"In your last {len(games)} games, I found {len(held)} moves where a check or a capture was the strongest "
            "thing and you played something quiet.",
            sure="wondering", may_mean="You may not have seen them, or you may have seen them and not trusted them.",
            other="Those are two very different things, and the board alone can't tell me which.",
            how="I compare your move with the strongest one in that position.", at=held,
            ask=ask("When there's a capture you're not sure about, what do you usually do?",
                    "I play it safe", "I often don't see it"),
            next={"text": "Before a quiet move, look at every check and every capture once.", **_TACTICS},
            topic="missed_tactic", weight=2))
    elif len(hasty) >= 5 and len(hasty) * 10 >= len(wrong) * 6:
        out.append(fact(
            "judgment.strikes_early", "judgment", "noticed", "Do you strike a move too soon?",
            f"In your last {len(games)} games, I found {len(hasty)} moves where you went for a check or a capture and "
            "a quiet move was stronger.",
            sure="wondering", may_mean="You may trust the attack one move too soon.",
            other="Or you may have missed what the other side had in reply.",
            how="I compare your move with the strongest one in that position.", at=hasty,
            ask=ask("Before a check or a capture, do you work out their answer?", "Usually", "Not always"),
            next={"text": "Before you take or check, say their best answer to yourself.", **_PLAY}, weight=2))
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
            at=[shown(r, "Your king was still in the middle here.") for g in long_enough if g["game_id"] not in castled
                for r in [r for r in rows[g["game_id"]] if (r.get("move_number") or 0) >= 12 and _fine(r)][:1]
                if _at_home(r)],
            ask=ask("Do you leave the king there on purpose?", "Yes, on purpose", "I forget about it"),
            topic="king_safety", weight=2))

    # The winning side swaps queens, so only games that were level at move 20 can say anything.
    off: List[Row] = []
    on: List[Row] = []
    for g in games:
        row = next((r for r in rows[g["game_id"]] if (r.get("move_number") or 0) >= 20), None)
        board = _board(row.get("fen_before")) if row else None
        stood = standing(row) if row else None
        # `abs(standing(row) or 0) <= 100` counted a game with NO score as level
        # and let it into the comparison.
        if board is not None and user_outcome(g) != "unknown" and stood is not None and abs(stood) <= 100:
            (on if board.queens else off).append(g)
    (off_won, off_all), (on_won, on_all) = _score(off), _score(on)
    gap = off_won / off_all - on_won / on_all if off_all and on_all else 0
    sure = abs(games_apart(off, on)) >= CLEAR_GAMES
    if sure or (min(off_all, on_all) >= 5 and abs(gap) >= 0.25):
        gone = gap > 0
        out.append(fact(
            "preferences.queens", "preferences", "preference",
            ("You do better once the queens are off" if gone else "You do better with the queens on") if sure else
            ("Do you like it better with the queens off?" if gone else "Do you like it better with the queens on?"),
            "In games that were level at move 20, you won "
            + (f"{of(off_won, off_all)} where the queens were gone, and {of(on_won, on_all)} where they were still there."
               if gone else
               f"{of(on_won, on_all)} where the queens were still there, and {of(off_won, off_all)} where they were gone."),
            sure="wondering",
            may_mean=("Calmer positions may suit you." if gone
                      else "You may be at your best when there is something to attack with."),
            other="It could still be luck. It is not many games.",
            counts=[count("Queens off", off_won, off_all, True), count("Queens on", on_won, on_all, True)],
            ask=ask("Which do you enjoy more?", "Queens off" if gone else "Queens on",
                    "Queens on" if gone else "Queens off"), weight=1.5))
    return out


# How long a player keeps going in lost positions is mostly how often he is lost.
_POSITION_NOT_PLAYER = {"plays_on_when_lost"}

# behaviour_profile's "balanced" line is the one it emits when every trait sits
# inside the middle half -- that is, when it has nothing to say. Its sentence,
# "Nothing about how you play stands out at either end", is one of the lines the
# brief names (C3). A student who is told that has been given a paragraph to
# say we measured him and found him unremarkable. Silence is the honest answer,
# and the page has plenty else to say.
_SAYS_NOTHING = {"balanced"}


def style(lines: Sequence[Mapping[str, str]], facts: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """What the "How you play" card used to say (services.behaviour_profile), as one insight.

    Each line is him set against other players over all of his moves. A line is
    left out where the page already says it, or where it is really about the
    positions he gets.
    """
    said = [str(line["sentence"]) for line in lines
            if line["trait"] not in _POSITION_NOT_PLAYER and line["trait"] not in _SAYS_NOTHING
            and not (line["trait"] == "moves_fast" and any(f["id"] == "thinking.quick" for f in facts))]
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


def _card(key: str, title: str, text: str, *, part: Optional[int] = None, whole: Optional[int] = None,
          label: str = "won", usual: Optional[Sequence[int]] = None, usual_label: Optional[str] = None,
          tone: str = "neutral", may_mean: Optional[str] = None, at: Sequence[Row] = (),
          weight: float = 1.0) -> Dict[str, Any]:
    return {"key": key, "title": title, "what_i_see": text, "what_it_may_mean": may_mean, "part": part,
            "whole": whole, "part_label": label if whole else None,
            "usual_part": usual[0] if usual else None, "usual_whole": usual[1] if usual else None,
            "usual_label": usual_label if usual else None, "tone": tone, "at": list(at), "weight": weight}


def shown(row: Row, said: str, good: bool = True) -> Dict[str, Any]:
    """A move to put on a board, with what to say about it."""
    return {**row, "said": said, "good": good}


def _drop(row: Row) -> Optional[int]:
    """What the move gave away, or None if we don't know."""
    before, after = _mine(row), after_move(row)
    return None if before is None or after is None else _clamp(before) - _clamp(after)


def _at_home(row: Row) -> bool:
    """Is his king still on one of the middle files of his own back rank?"""
    board = _board(row.get("fen_before"))
    king = board.king(board.turn) if board is not None else None
    return king is not None and chess.square_file(king) in (3, 4) and (
        chess.square_rank(king) == (0 if board.turn else 7))


def _fine(row: Row) -> bool:
    """A sound move: it did not give much away."""
    drop = _drop(row)
    return drop is not None and drop < 100


def _behind(game: Row, rows: Moves) -> Optional[Dict[str, Any]]:
    """A sound move he made while the game was going against him."""
    mine = rows[game["game_id"]]
    row = next((r for r in mine if (standing(r) or 0) <= BEHIND and (r.get("cp_loss") or 0) < 50), None)
    if row is None:
        return None
    end = {"win": "you went on to win", "draw": "you saved a draw"}.get(user_outcome(game))
    return shown(row, "You were clearly behind here" + (f", and {end}." if end else "."))


def _saved(games: Sequence[Row], rows: Moves) -> List[Row]:
    return [g for g in games if user_outcome(g) in ("win", "draw")
            and _reached(rows[g["game_id"]], lambda s: s <= BEHIND) is not None]


def _sound_card(key: str, title: str, these: Sequence[Row], least: int, say: Callable[[int, int], str],
                good: str, bad: str, wonder: str = WONDER) -> List[Dict[str, Any]]:
    """How many of these moves were sound, and one of them on a board.

    No tone, and no bar. A share is not a verdict: 76 sound moves out of 108
    after a mistake is neither a strength nor a concern, and the cut-offs that
    used to decide which (0.75 and 0.85, or 0.85 and 0.92 in a busy position)
    were chosen by nobody out of nothing. Said as a count, it is a fact; given
    a colour, it became the position-difficulty comparison we removed.

    What he is asked about is whether there is something to look AT -- a move
    of his own in this kind of position that was not sound. That is a fact
    about his games, not a judgement on them, and the question the card asks
    is exactly the offer to look at that move. `at` holds one kind or the
    other, never both: `_examples_for` picks the board by what it can explain,
    so a mixed list would show praise or a mistake at random.
    """
    n, fine = len(these), [r for r in these if _fine(r)]
    if n < least:
        return []
    off = [shown(r, bad, False) for r in these if big_mistake(r)]
    return [_card(key, title, say(len(fine), n), part=len(fine), whole=n, label="sound moves",
                  may_mean=wonder if off else None, weight=2,
                  at=off or [shown(r, good) for r in fine if (r.get("cp_loss") or 0) <= 20])]


def situations(games: Sequence[Row], rows: Moves, listed: Sequence[Row]) -> List[Dict[str, Any]]:
    """What happened in each kind of position, as it happened, with one of his
    own games. `games` have their moves; `listed` is the longer list of results.

    Nothing is set against anything else here and no reason is given: most of
    these positions are harder for everybody. Where it is worth a look, the
    coach asks to look.

    No card is called good or bad. Every one of them is `tone="neutral"`: the
    shares that used to decide (62% and 71% of winning positions, three games
    saved, half the games against lower-rated players) were arbitrary in the
    same way the difficulty comparison we removed was arbitrary, and a colour
    on a count is that comparison coming back as decoration. What varies now
    is only the board -- a game or move of this kind that did not go his way,
    when he has one -- and the question that offers to look at it.

    A consequence to keep in mind, not a bug: `arrange` promoted a coloured
    card into The Player Behind the Moves, so with every card neutral that
    section no longer carries a "situations" dimension at all. The cards all
    stay on the page.
    """
    if len(games) < 5 and len(listed) < 5:
        return []
    out: List[Dict[str, Any]] = []

    ahead = [g for g in games if user_outcome(g) != "unknown"
             and _reached(rows[g["game_id"]], lambda s: s >= AHEAD) is not None]
    won, n = _score(ahead)
    if n >= 3:
        got_away, kept = [], []
        for g in ahead:
            mine = rows[g["game_id"]]
            if user_won(g):
                kept += [shown(r, "You were clearly ahead here, and you went on to win.")
                         for r in mine if (standing(r) or 0) >= AHEAD and (r.get("cp_loss") or 0) <= 20][:1]
            else:
                got_away += [shown(r, "You were clearly ahead here, and this one got away.", False)
                             for r in mine if big_mistake(r) and (standing(r) or 0) >= AHEAD][-1:]
        out.append(_card("winning", "When you are winning",
                         f"You were clearly ahead in {n} of your last {len(games)} games and won {of(won, n)}.",
                         part=won, whole=n, weight=2.5, at=got_away or kept,
                         may_mean="I'm not sure why those got away. Shall we look at one together?"
                         if got_away else None))

    behind = [g for g in games if user_outcome(g) != "unknown"
              and _reached(rows[g["game_id"]], lambda s: s <= BEHIND) is not None]
    saved, n = _saved(behind, rows), len(behind)
    if n >= 3:
        out.append(_card("losing", "When you are losing",
                         f"You were clearly behind in {n} of your last {len(games)} games"
                         + (f", and you still saved {len(saved)} of them." if saved else
                            ". None of those came back this time."),
                         part=len(saved), whole=n, label="saved", weight=2.4,
                         at=[r for g in reversed(saved or behind) for r in [_behind(g, rows)] if r]))

    short, after, busy, quiet = [], [], [], []
    for g in games:
        clock, slipped = _clock(rows[g["game_id"]]), False
        for r in rows[g["game_id"]]:
            stood, left = standing(r), r.get("time_left_seconds")
            was, slipped = slipped, big_mistake(r)
            if stood is None or stood <= BEHIND or _drop(r) is None:
                continue                                     # a lost game says little about one move
            if was:
                after.append(r)
            if (r.get("move_number") or 0) <= OPENING_OVER:
                continue
            if clock and isinstance(left, (int, float)) and left <= 0.15 * clock[0]:
                short.append(r)
            crowd = _crowd(r)
            (busy if crowd == 2 else quiet if crowd == 0 else []).append(r)
    if len(games) >= 5:
        out += _sound_card(
            "after_a_mistake", "After a mistake", after, 5,
            lambda k, n: f"After a big mistake, your next move was sound {k} of {n} times.",
            "You had just made a mistake, and you came straight back with a sound move.",
            "You had just made a mistake before this one.")
        out += _sound_card(
            "short_clock", "When your time is short", short, 8,
            lambda k, n: f"With your clock nearly gone, {k} of your {n} moves were sound.",
            "Your clock was nearly gone here, and you still found a sound move.", "Your clock was nearly gone here.",
            "I'd like to know what those moments feel like. Shall we look at one together?")
        out += _sound_card(
            "complicated", "When it gets complicated", busy, 20,
            lambda k, n: f"In busy positions, with lots of captures on the board, {k} of your {n} moves were sound.",
            "There was a lot going on here, and you found a sound move.", "There was a lot going on here.",
            "I'm not sure what you look at first in those. Shall we look at one together?")
        out += _sound_card(
            "quiet", "When it is quiet", quiet, 20,
            lambda k, n: f"In quiet positions, with little to capture, {k} of your {n} moves were sound.",
            "Nothing much was happening here, and you found a sound move.", "Nothing much was happening here.",
            "I wonder what you look for when nothing is going on. Shall we look at one together?")

    for key, title, side, strong in (("stronger_opponents", "Against stronger players", "above", True),
                                     ("weaker_opponents", "Against lower-rated players", "below", False)):
        these = [g for g in listed if _gap(g) is not None and (_gap(g) <= -50 if strong else _gap(g) >= 50)]
        k, n = _score(these)
        if n < 5:
            continue
        lost, beat = [], []
        for g in these:
            mine = rows.get(g["game_id"]) or []
            if user_won(g):
                beat += [shown(r, f"You won this one against a player rated {side} you.") for r in mine if _sound(r)
                         and (r.get("move_number") or 0) > OPENING_OVER][-1:]
            elif user_lost(g):
                # Not "it got away": against a stronger player that would claim he had it.
                lost += [shown(r, f"You lost this one, against a player rated {side} you.", False)
                         for r in mine if big_mistake(r)][-1:]
        out.append(_card(
            key, title, f"You won {of(k, n)} games against players rated {side} you.", part=k, whole=n,
            may_mean="I can't tell why from the results. Shall we look at one together?" if lost else None,
            at=lost or beat, weight=2.2 if strong else 1.2))

    seen: Dict[str, List[Row]] = defaultdict(list)
    fifth: Dict[str, Row] = {}
    for g in games:
        r = next((r for r in rows[g["game_id"]] if r.get("move_number") == 5), None)
        if r and r.get("fen_before"):
            fifth[g["game_id"]] = r
            seen[" ".join(str(r["fen_before"]).split()[:2])].append(g)
    for key, title, these, how, board in (
            ("familiar_openings", "In openings you know", [g for gs in seen.values() if len(gs) >= 4 for g in gs],
             "started the way yours often do", "This game started the way yours often do, and you won it."),
            ("new_openings", "In new openings", [g for gs in seen.values() if len(gs) == 1 for g in gs],
             "went somewhere new early on", "This one went somewhere new early on, and you won it.")):
        k, n = _score(these)
        if n >= 6:
            out.append(_card(key, title, f"You won {of(k, n)} games that {how}.", part=k, whole=n,
                             at=[shown(fifth[g["game_id"]], board) for g in these
                                 if user_won(g) and _sound(fifth[g["game_id"]])], weight=1.1))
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


def _taking_fails(move: chess.Move, after: chess.Board) -> bool:
    """Is there a line that shows taking this piece does not work?

    Every capture of it is answered, off the board and without the engine: he
    either mates at once, or takes back at least as much as he just lost.

    Measured on the 60-game fixture: 3 moves reach `left_on_purpose`'s gate and
    0 of them have a line this can find. One is the Giuoco Piano
    `r2q1k1r/pppb1ppp/2np1n2/2b1p1B1/2B1P3/2NP1N2/PPP2PPP/R2Q1RK1` Nxe5, where
    taking really does fail -- after Nxe5 Nxe5, d4 forks the bishop and the
    knight. d4 is a quiet move, so neither this nor `tactic_payoff`'s
    exhaustive 3-ply (ply 3 counts only captures) can see the payoff. So this
    is a floor, not the truth: True means a line was found, False means none
    was found, NOT that taking works.

    Which is why it decides the WORDING and never whether to speak. Dropping
    the praise where no line is found would have deleted a true strength in
    the position above.
    """
    mine = after.piece_at(move.to_square)
    takes = [m for m in after.legal_moves if m.to_square == move.to_square]
    if mine is None or not takes:
        return False                 # nothing could take it, so there is nothing to claim
    lost = _WORTH[mine.piece_type]
    for take in takes:
        then = _pushed(after, take)
        if any(_mates(_pushed(then, reply)) for reply in then.legal_moves):
            continue                                  # mate answers anything
        theirs = [square for square, piece in then.piece_map().items()
                  if piece.color != then.turn and then.attackers(then.turn, square)]
        back = max([_exchange(then, square) for square in theirs] or [0])
        if back < lost:
            return False                              # this capture works for them
    return True


def _pushed(board: chess.Board, move: chess.Move) -> chess.Board:
    out = board.copy(stack=False)
    out.push(move)
    return out


def left_on_purpose(row: Row) -> Optional[str]:
    """A piece went where it could be taken, and the move was still the best one.

    Three things have to hold together: the exchange really loses material, the
    engine still calls the move as good as anything, and he still stands better
    although he is not ahead in material. If he was simply a queen up, losing a
    bishop "worked" too, and praising that would be wrong.

    What this may NOT say is that taking fails. "The move was as good as
    anything" and "your opponent should not take" are different claims: the
    opponent's best reply may well be the capture, winning a pawn, with him
    still the better off for having played it. The old sentence said the second
    thing on the strength of the first. Now it says the first, which is what
    the engine actually checked, and only `_taking_fails` -- a real line -- is
    allowed to say the second.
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
    where = (f"Your {chess.piece_name(board.piece_at(move.from_square).piece_type)} on "
             f"{chess.square_name(move.to_square)} could be taken")
    if _taking_fails(move, after):
        return f"{where}, but taking it would not have worked for your opponent."
    return f"{where}, and you played it anyway. It was still as good a move as any on the board."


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


# kind -> (headline if he does it often, headline if once, why it was good, what we do with it)
_STRENGTH = {
    "left": ("You know when a piece can stay where it is", "You put a piece where it could be taken, and it was right",
             # Not "taking it would not have worked": see left_on_purpose. What
             # was checked is that the move was as good as any, with the piece
             # standing where it could be taken.
             "Most players rule a move like that out without looking. You looked, and it was as good a move as any "
             "on the board.",
             "That is a good eye. I'd like to give you more positions where the safe-looking move is not the best one."),
    "saved": ("You see it when they attack something", "You saw what was coming",
              "Your opponent's move carried a threat. You dealt with it before getting on with your own plan.",
              "We can use that same look in harder positions."),
    "took": ("You take what they leave", "You took what they left",
             "A loose piece only helps you if you notice it. You noticed, and you checked that you could keep it.",
             "So we can spend our time on the harder part, which is making something loose in the first place."),
}


def good_moves(games: Sequence[Row], rows: Moves) -> List[Dict[str, Any]]:
    """Good decisions, each with its board. Three games or more make one "recurring"."""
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
        if hits:
            always, once, why, use = _STRENGTH[kind]
            again = len(hits) >= 3
            out.append({"id": f"strength.{kind}", "kind": "recurring" if again else "moment",
                        "headline": always if again else once, "why_it_was_good": why,
                        "how_we_use_it": use if again else None,
                        "text": f"I saw this in {len(hits)} of your last {len(looked)} games." if again else hits[0][1],
                        "at": hits[:3], "once": {"kind": "moment", "headline": once, "how_we_use_it": None,
                                                 "text": hits[0][1], "at": hits[:1]}})
    return out


# --------------------------------------------------------------------------
# moments: one real position, told in words
# --------------------------------------------------------------------------
_ENDED = {"win": "you won it", "loss": "you lost it", "draw": "it was drawn"}


def _opening_of(game: Row, rows: Sequence[Row]) -> Optional[str]:
    """What Lichess calls the opening of this game, from the board. No network."""
    from services.lichess_openings_local import name_for_fen

    best = None
    for row in rows[:24]:                      # the deepest named position wins
        fen = row.get("fen_before")
        if fen:
            got = name_for_fen(str(fen))
            if got:
                best = got[0]
    return best


def _told_as_a_moment(game: Row, row: Row, what: str, opening: Optional[str] = None) -> Optional[str]:
    """One position of his, in a sentence: when, which colour, which opening,
    what the opponent had just done, what he played, how the game ended.

    This is the whole point of a moment note. `make_brief` hands the model a
    note's words and nothing else, so a note that says "a good many of your big
    mistakes come on fast moves" can only ever become a letter about fast
    moves in general -- true of the student, and true of thousands of others.
    A note that says what happened on a Tuesday in a Caro-Kann can only become
    a letter about him. Every part of it comes off the board or the game row;
    none of it is the model's.
    """
    from services.progress_student import _day, _when

    got = _moved(row)
    if not got:
        return None
    board, move, _ = got
    when = _day(_when(game.get("played_at_utc")))
    colour = "White" if str(game.get("user_color") or "").lower().startswith("w") else "Black"
    # Lichess opening names carry their own colons ("Italian Game: Giuoco
    # Piano"), so the sentence runs on commas and never puts one of its own
    # next to theirs.
    where = f"as {colour} in the {opening}" if opening else f"as {colour}"
    said = f"On {when}, {where}" if when else f"In one game, {where}"
    # The opponent's last move is not stored on the row; it comes off the PGN,
    # which `replay_to` already walks to this exact position.
    frames = replay_to(game.get("pgn"), row, moves=2)
    theirs = next((f["san"] for f in frames if f["by"] == "opponent" and not f["key"]), None)
    before = f" They had just played {theirs}." if theirs else ""
    end = _ENDED.get(user_outcome(game))
    return (f"{said}, you played {board.san(move)} at move {row.get('move_number')}."
            f"{before} {what}" + (f" In the end {end}." if end else "")).strip()


def moments(games: Sequence[Row], rows: Moves, objective: Optional[Mapping[str, Any]] = None) -> List[Dict[str, Any]]:
    """A few real positions of his, each told in words, newest first.

    Four kinds, because four are enough to make a letter his and few enough
    that the coach still has room to choose: the move a loss turned on, a slip
    on the very thing he is working on, a good move we can prove, and a game he
    brought back. Each is one game, named and dated, never a count.

    These notes are deliberately kept out of `words_key` (services.journey): a
    new game would otherwise buy a new letter every time, which is both a bill
    and a letter that says the same thing about a different Tuesday.
    """
    from services.student_evidence import turning_points

    out: List[Dict[str, Any]] = []
    looked = list(games[:GAMES_READ])
    by_id = {g["game_id"]: g for g in looked}
    named: Dict[str, Optional[str]] = {}        # the opening, worked out once per game we use

    def put(id: str, kind: str, headline: str, game: Row, row: Row, what: str, weight: float) -> None:
        """`kind` says only which way the board reads, "good" or not.

        Every moment is `kind="noticed"`: one game is not a habit (the brief --
        one sound move or one wrong answer is an example). Called a difficulty
        it would owe another reading and a question, which is what a claim
        about a tendency owes; called a strength it would owe more than one
        game, which is what "something you do well" owes. It is neither. And
        its dimension is "moments", which is deliberately not in `DIMENSIONS`,
        so `arrange` leaves it off the page: these notes exist to give the
        coach's letter one real position to write about, and the page already
        shows its boards in its own sections.
        """
        key = str(game.get("game_id"))
        if key not in named:
            named[key] = _opening_of(game, rows.get(key) or [])
        said = _told_as_a_moment(game, row, what, named[key])
        if said:
            out.append(fact(id, "moments", "noticed", headline, said, sure="clear",
                            at=[shown(row, said, kind == "good")], weight=weight))

    # The move one loss turned on. NOT gated on `one_cause`: that gate asks
    # whether a single thing explains most of his losses, which is a claim
    # about all of them. This is a claim about one game, and the game turned
    # where it turned whether or not the rest of them did.
    _, found = turning_points(looked, rows)
    turned = {str((row or {}).get("game_id")): row for rows_of in found.values() for row, _ in rows_of if row}
    for game in looked:                         # newest first, as they are read
        row = turned.get(str(game.get("game_id")))
        if row is not None:
            put("moment.turning", "turn", "The move this one turned on", game, row,
                "That was where it got away.", 3.2)
            break

    # A slip on the very thing he is working on. The topic of a move comes from
    # `student_evidence._topic_of`, which reads the stored quality_id -- the
    # same resolver the loss study uses. There is no `cognitive_gap` on these
    # rows (checked: the move rows carry cp_loss, destination_safety_exact,
    # responded_to_threat and the rest, and no gap field at all), so keying on
    # one would have quietly never fired.
    topic = (objective or {}).get("topic_key")
    if topic:
        from services.student_evidence import _topic_of

        for game in looked:
            slip = next((r for r in rows.get(game["game_id"]) or []
                         if big_mistake(r) and _topic_of(r) == topic), None)
            if slip is not None:
                # Where the board and both exchange provers agree what went
                # wrong, say that instead of "this is the one we work on".
                loose = loose_piece(slip)
                put("moment.objective", "slip", "The thing we are working on, in a game", game, slip,
                    loose[1] if loose else "That is the one we are working on, in a real game.", 3.1)
                break

    for good in good_moves(looked, rows):
        row, text = (good.get("at") or [(None, "")])[0]
        if row is not None and row.get("game_id") in by_id:
            put("moment.good", "good", str(good.get("headline") or "A good decision"),
                by_id[row["game_id"]], row, text, 3.0)
            break

    for game in reversed(_saved([g for g in looked if user_outcome(g) in ("win", "draw")], rows)):
        shown_row = _behind(game, rows)
        if shown_row:
            put("moment.comeback", "good", "A game you brought back", game, shown_row,
                "You were clearly behind here and did not let go of it.", 2.9)
            break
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
            reply, text = loose[0], f"{text} {loose[1]}" if text else loose[1]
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
