"""Clock practice (FOUNDATION/m9/9H_teach_the_clock_scope.md, signed 18 Dec).

Short positions from the student's own games, played on Play with Coach's
existing start-from-a-position path with a running clock. The right answer is
not the best move: it is a safe move, played fast. "Safe" is the engine's call
(the move keeps the result the position had), so a fast move that throws the
game away is wrong, and a slow safe move is not right either (old V3 rule).

No new page, board or store: the board is Play with Coach (starting_fen +
time_control), the record is the coach memory (coaching_topics, topic
time_management).

Provisional numbers, to be locked on the cohort (/lock-via-data, scope 7):
MIN_HOLDING_MOVES, FROM_MOVE, MAX_PIECES, MOVE_SECONDS. HOLD_MARGIN_CP and
UNSAFE_MIN_DROP_CP were locked on the cohort (see below).
"""
from __future__ import annotations

import io
import logging
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

import chess
import chess.engine
import chess.pgn

logger = logging.getLogger(__name__)

TOPIC = "time_management"
SOURCE = "clock_practice"

ENGINE_DEPTH = 18            # scope 3.1
ENGINE_MULTIPV = 8
# A result band, from the student's side: winning, holding, or losing. A move
# "keeps the result" when it stays in the band the best move gives.
# Locked 18 Dec on 222 clock positions of S11, S07, S05 (depth 18,
# multipv 8; FOUNDATION/m9/9H_lock_hold_margin.md). Edges 100/150/200/300
# were flat (no cliff); at 200, 5 of 155 graded moves were called "gave it
# away" while losing under 100 cp. 150 with a 100 cp minimum loss for
# "gave it away" had 0 of those, 2 of 175 "safe" moves losing 300+ (as
# 200 had), and the most positions (23 vs 20). Small differences: re-check
# when more students have clock positions.
HOLD_MARGIN_CP = 150
UNSAFE_MIN_DROP_CP = 100
# Several moves must keep the result; an only-move position tests technique,
# not the clock (scope 3.1).
MIN_HOLDING_MOVES = 3
# From this move on, with the opponent on at least twice the student's time.
# The 9F clock habit names each student's own move (S11 35, S07 30); it is
# not on working-code yet, so this is the floor until it is.
FROM_MOVE = 30
TIME_RATIO = 2.0
# An ending: few pieces besides kings and pawns.
MAX_PIECES = 6
# One fixed short time per position (open question 1 in the scope; this is
# the simpler of the two answers until Mohit picks).
MOVE_SECONDS = 15
DRILL_SIZE = 5
GAMES_READ = 30
ENGINE_CHECKS = 12           # depth-18 checks per request, at most
# A quick shallow look first; only positions that pass it get the depth-18
# check (S11: 79 candidates, 8 good, 256 s at full depth for all of them).
SCREEN_DEPTH = 10
SCREENS = 120

QUESTION = "They have far more time than you. Find a safe move, fast."
# Where the drill opens: Play with Coach from a position, clock on.
ENTRY_URL = "/play-with-coach?mode=practice&clock=1"
# Scope section 2, words only.
LINES = {
    "safe_fast": "Safe and fast. That is the habit.",
    "safe_slow": "Safe, but slow. In a game, that is where the clock goes.",
    "fast_unsafe": "Fast, but it gave the game away. Safe first, then fast.",
    "slow_unsafe": "Too slow, and not safe. First find a move that keeps you safe, then play it quickly.",
}
# The end of a run, by how many tries were safe and fast: more than half,
# some, or none. Words only (scope section 2).
END_LINES = {
    "most": "You kept it safe and fast in most of them. Next game: keep doing exactly that.",
    "some": "Some were safe and fast. Next game: safe first, then fast.",
    "none": "Not yet. Next game: first find a move that keeps you safe, then play it quickly.",
}


def end_key(codes: Sequence[str]) -> str:
    good = sum(1 for c in codes if c == "safe_fast")
    if codes and good * 2 > len(codes):
        return "most"
    return "some" if good else "none"


# --------------------------------------------------------------------------
# Positions
# --------------------------------------------------------------------------
def _pieces(board: chess.Board) -> int:
    return sum(1 for p in board.piece_map().values() if p.piece_type not in (chess.KING, chess.PAWN))


def clock_moments(pgn: str, colour: chess.Color, from_move: int = FROM_MOVE,
                  max_pieces: int = MAX_PIECES) -> List[Dict[str, Any]]:
    """Positions where the student was to move, at or after `from_move`, in an
    ending, with the opponent on at least twice the student's clock. The
    clocks are the PGN's own [%clk] marks (what each side had after its last
    move). A game without clocks gives nothing."""
    try:
        game = chess.pgn.read_game(io.StringIO(pgn or ""))
    except Exception:                                   # noqa: BLE001
        return []
    if game is None:
        return []
    out: List[Dict[str, Any]] = []
    clocks: Dict[bool, Optional[float]] = {chess.WHITE: None, chess.BLACK: None}
    node = game
    while node.variations:
        board = node.board()
        nxt = node.variations[0]
        if board.turn == colour and board.fullmove_number >= from_move:
            mine, theirs = clocks[colour], clocks[not colour]
            if mine and theirs and theirs >= TIME_RATIO * mine and _pieces(board) <= max_pieces \
                    and not board.is_game_over():
                out.append({"fen": board.fen(), "move_number": board.fullmove_number,
                            "played": nxt.move.uci(), "ratio": theirs / mine})
        clk = nxt.clock()
        if clk is not None:
            clocks[board.turn] = float(clk)
        node = nxt
    return out


def _side_score(score: chess.engine.PovScore, colour: chess.Color) -> int:
    return score.pov(colour).score(mate_score=100000)


def band(cp: int) -> int:
    """+1 winning, 0 holding, -1 losing, from the student's side."""
    if cp >= HOLD_MARGIN_CP:
        return 1
    if cp <= -HOLD_MARGIN_CP:
        return -1
    return 0


def holding_moves(fen: str, engine: chess.engine.SimpleEngine,
                  depth: int = ENGINE_DEPTH) -> Optional[Dict[str, Any]]:
    """The moves that keep the result the best move keeps, at depth 18. None
    when the engine gives nothing usable."""
    board = chess.Board(fen)
    colour = board.turn
    try:
        infos = engine.analyse(board, chess.engine.Limit(depth=depth),
                               multipv=min(ENGINE_MULTIPV, board.legal_moves.count()))
    except Exception:                                   # noqa: BLE001
        logger.warning("clock practice: engine failed on %s", fen, exc_info=True)
        return None
    scored = [(i["pv"][0].uci(), _side_score(i["score"], colour)) for i in infos if i.get("pv")]
    if not scored:
        return None
    best_cp = scored[0][1]
    best_band = band(best_cp)

    def keeps(cp):
        return band(cp) == best_band or best_cp - cp < UNSAFE_MIN_DROP_CP

    holds = [uci for uci, cp in scored if keeps(cp)]
    # `drops`: a searched move falls out of the band, so the choice matters.
    return {"band": best_band, "best": best_cp, "holds": holds, "drops": not keeps(scored[-1][1])}


def worth_drilling(held: Optional[Dict[str, Any]]) -> bool:
    """A result worth keeping (winning or holding, never already lost), with
    several moves that keep it and at least one that throws it away. In a
    lost position every move "keeps the result", so it teaches nothing (seen
    on S11's first served position, 18 Dec)."""
    return bool(held) and held["band"] >= 0 and held["drops"] \
        and len(held["holds"]) >= MIN_HOLDING_MOVES


def drill_position(user_id: str, game: Dict[str, Any], moment: Dict[str, Any],
                   held: Dict[str, Any]) -> Dict[str, Any]:
    board = chess.Board(moment["fen"])
    return {
        "position_id": f"game_{game['game_id']}_m{moment['move_number']}",
        "fen": moment["fen"],
        "to_move": "white" if board.turn == chess.WHITE else "black",
        "game_id": game["game_id"],
        "move_number": moment["move_number"],
        "seconds": MOVE_SECONDS,
        "time_control": f"{MOVE_SECONDS / 60:g}+0",
        "their_seconds": their_seconds(moment.get("ratio")),
        "question": QUESTION,
        "topic_key": TOPIC,
    }


def their_seconds(ratio: Optional[float]) -> int:
    """The opponent's clock on the drill board: his game's gap, scaled to
    the drill's short clock, so "they have far more time than you" is what
    the two clocks show. A position kept before the gap was stored gets the
    smallest gap any kept position has (TIME_RATIO)."""
    r = ratio if ratio and ratio >= TIME_RATIO else TIME_RATIO
    return int(round(MOVE_SECONDS * min(r, 20.0)))


def _colour(game: Dict[str, Any]) -> chess.Color:
    c = str(game.get("user_color") or game.get("user_plays_as") or "white").lower()
    return chess.WHITE if c == "white" else chess.BLACK


GAME_FIELDS = {"_id": 0, "game_id": 1, "pgn": 1, "user_color": 1, "user_plays_as": 1, "date": 1,
               "imported_at": 1}


async def own_games(db, user_id: str, limit: int = GAMES_READ,
                    fields: Optional[Dict[str, int]] = None) -> List[Dict[str, Any]]:
    """His newest games with a PGN, never a coach game."""
    cur = db.games.find(
        {"user_id": user_id, "pgn": {"$exists": True, "$ne": ""},
         "platform": {"$nin": ["coach", "chessguru"]}},
        fields or GAME_FIELDS).sort([("date", -1), ("imported_at", -1)]).limit(limit)
    return await cur.to_list(limit)


def position_for_game(user_id: str, game: Dict[str, Any], engine,
                      screens: int = SCREENS, checks: int = ENGINE_CHECKS):
    """The first position of this game worth drilling, or None, with the
    shallow and deep searches it cost. Sync."""
    screened = spent = 0
    for moment in clock_moments(game.get("pgn") or "", _colour(game)):
        if spent >= checks or screened >= screens:
            break
        screened += 1
        if not worth_drilling(holding_moves(moment["fen"], engine, SCREEN_DEPTH)):
            continue
        spent += 1
        held = holding_moves(moment["fen"], engine)
        if worth_drilling(held):
            return drill_position(user_id, game, moment, held), screened, spent
    return None, screened, spent


def pick_positions(user_id: str, games: Sequence[Dict[str, Any]], engine,
                   size: int = DRILL_SIZE, checks: int = ENGINE_CHECKS) -> List[Dict[str, Any]]:
    """Up to `size` positions, at most one per game, newest games first, each
    with several moves that keep the result (engine-checked). Sync: run it in
    a thread."""
    out: List[Dict[str, Any]] = []
    spent = screened = 0
    for game in games:
        if len(out) >= size or spent >= checks or screened >= SCREENS:
            break
        pos, s, d = position_for_game(user_id, game, engine, SCREENS - screened, checks - spent)
        screened, spent = screened + s, spent + d
        if pos:
            out.append(pos)
    return out


# --------------------------------------------------------------------------
# Kept positions: on the time_management topic in the coach memory, so a tap
# serves at once. Picked after each analysed game (analysis_worker) and, for
# games analysed before this existed, in the background on the first visit.
# --------------------------------------------------------------------------
KEPT = 20                    # positions kept, newest games first
READ_KEPT = 200              # game ids already looked at


async def kept(db, user_id: str) -> Dict[str, Any]:
    doc = await db.coaching_topics.find_one(
        {"user_id": user_id, "topic_key": TOPIC},
        {"_id": 0, "clock_positions": 1, "clock_games_read": 1, "clock_tried": 1})
    return doc or {}


def to_serve(doc: Dict[str, Any], size: int = DRILL_SIZE) -> List[Dict[str, Any]]:
    """Positions not tried yet first, newest games first; then the tried
    ones, so a student who has done them all still gets a run."""
    tried = set(doc.get("clock_tried") or [])
    # The question is today's words, not the words stored with the position:
    # positions kept before a rewording still said "twice your time" (18 Dec).
    kept_ = [{**p, "question": QUESTION, "their_seconds": p.get("their_seconds") or their_seconds(None)}
             for p in doc.get("clock_positions") or []]
    fresh = [p for p in kept_ if p.get("position_id") not in tried]
    again = [p for p in kept_ if p.get("position_id") in tried]
    return (fresh + again)[:size]


async def keep(db, user_id: str, positions: Sequence[Dict[str, Any]], read: Sequence[str],
               order: Sequence[str]) -> None:
    """Merge new positions in and mark games as read. `order`: his game ids,
    newest first, so kept positions follow his games. A student with no
    time_management topic yet gets the topic with no events: nothing has
    happened on it, so no surface reads it as advice or practice."""
    doc = await kept(db, user_id)
    by_game = {p["game_id"]: p for p in doc.get("clock_positions") or []}
    by_game.update({p["game_id"]: p for p in positions})
    rank = {g: i for i, g in enumerate(order)}
    merged = sorted(by_game.values(), key=lambda p: rank.get(p["game_id"], len(rank)))[:KEPT]
    seen = list(dict.fromkeys(list(doc.get("clock_games_read") or []) + list(read)))[-READ_KEPT:]
    from datetime import datetime, timezone
    await db.coaching_topics.update_one(
        {"user_id": user_id, "topic_key": TOPIC},
        {"$set": {"clock_positions": merged, "clock_games_read": seen},
         "$setOnInsert": {"user_id": user_id, "topic_key": TOPIC, "events": [],
                          "created_at": datetime.now(timezone.utc)}},
        upsert=True)


def read_games_sync(user_id: str, games: Sequence[Dict[str, Any]], engine,
                    screens: int = SCREENS, checks: int = ENGINE_CHECKS):
    """Each game once: its position (if any) and its id as read. Stops at the
    budget, leaving the rest unread for the next call."""
    found, read = [], []
    screened = spent = 0
    for game in games:
        if screened >= screens or spent >= checks:
            break
        pos, s, d = position_for_game(user_id, game, engine, screens - screened, checks - spent)
        screened, spent = screened + s, spent + d
        read.append(game["game_id"])
        if pos:
            found.append(pos)
    return found, read


async def refresh(db, user_id: str, engine_factory, checks: int = ENGINE_CHECKS) -> int:
    """Read his games not read yet (newest first) and keep what they give.
    Returns the number of positions found."""
    games = await own_games(db, user_id)
    doc = await kept(db, user_id)
    done = set(doc.get("clock_games_read") or [])
    unread = [g for g in games if g.get("game_id") and g["game_id"] not in done]
    if not unread:
        return 0
    import asyncio

    def run():
        eng = engine_factory()
        try:
            return read_games_sync(user_id, unread, eng, checks=checks)
        finally:
            eng.quit()

    found, read = await asyncio.to_thread(run)
    await keep(db, user_id, found, read, [g["game_id"] for g in games])
    return len(found)


async def keep_game(db, user_id: str, game_id: str, engine_factory) -> int:
    """One analysed game: its position (if any) kept, its id marked read.
    The worker calls this at the end of a job; it never reads other games."""
    doc = await kept(db, user_id)
    if game_id in set(doc.get("clock_games_read") or []):
        return 0
    game = await db.games.find_one({"game_id": game_id, "user_id": user_id}, GAME_FIELDS)
    if not game or not game.get("pgn"):
        return 0
    import asyncio

    def run():
        eng = engine_factory()
        try:
            return read_games_sync(user_id, [game], eng)
        finally:
            eng.quit()

    found, read = await asyncio.to_thread(run)
    order = [g["game_id"] for g in await own_games(db, user_id, fields={"_id": 0, "game_id": 1})]
    await keep(db, user_id, found, read, order)
    return len(found)


async def has_unread(db, user_id: str, doc: Dict[str, Any]) -> bool:
    done = set(doc.get("clock_games_read") or [])
    games = await own_games(db, user_id, fields={"_id": 0, "game_id": 1})
    return any(g.get("game_id") not in done for g in games)


async def ready(db, user_id: str) -> bool:
    """Is clock practice a built activity for this student: at least one
    kept position? For the 9C guard (a clock lead may show only once its
    teaching activity exists): coaching_objective can point {"habit":
    "clock"} at ENTRY_URL when this is true."""
    return bool((await kept(db, user_id)).get("clock_positions"))


async def mark_tried(db, user_id: str, position_id: Optional[str]) -> None:
    if not position_id:
        return
    try:
        await db.coaching_topics.update_one(
            {"user_id": user_id, "topic_key": TOPIC},
            {"$addToSet": {"clock_tried": str(position_id)[:200]}})
    except Exception as exc:                            # noqa: BLE001
        logger.warning("clock practice: tried not kept (%s)", str(exc)[:160])


# --------------------------------------------------------------------------
# Grading
# --------------------------------------------------------------------------
def keeps_result(fen: str, move_uci: str, engine) -> Optional[bool]:
    """Does this move keep the band the best move keeps? Read from the
    position after the move, so a move outside the engine's top list is still
    judged. None when the engine gives nothing."""
    board = chess.Board(fen)
    colour = board.turn
    move = chess.Move.from_uci(move_uci)
    if move not in board.legal_moves:
        return None
    held = holding_moves(fen, engine)
    if not held:
        return None
    if move_uci in held["holds"]:
        return True
    board.push(move)
    if board.is_checkmate():
        return True
    if board.is_game_over():
        return band(0) == held["band"] or held["best"] < UNSAFE_MIN_DROP_CP
    try:
        info = engine.analyse(board, chess.engine.Limit(depth=ENGINE_DEPTH))
    except Exception:                                   # noqa: BLE001
        return None
    after = _side_score(info["score"], colour)
    return band(after) == held["band"] or held["best"] - after < UNSAFE_MIN_DROP_CP


def verdict(safe: bool, seconds: Optional[float], limit: float = MOVE_SECONDS) -> str:
    fast = seconds is not None and 0 <= float(seconds) <= limit
    if safe:
        return "safe_fast" if fast else "safe_slow"
    return "fast_unsafe" if fast else "slow_unsafe"


def as_uci(fen: str, move: str) -> Optional[str]:
    board = chess.Board(fen)
    for parse in (board.parse_san, chess.Move.from_uci):
        try:
            m = parse(move)
            if m in board.legal_moves:
                return m.uci()
        except Exception:                               # noqa: BLE001
            continue
    return None


async def record_try(db, user_id: str, session_id: Optional[str], code: str) -> None:
    """practice_completed on time_management, with the answer's code. Never
    raises: not remembering is not a reason to stop the drill."""
    try:
        from services.coaching_relationship import record_once
        if session_id:
            await record_once(db, user_id, TOPIC, "practice_completed", SOURCE,
                              ref={"kind": "pwc_session", "id": str(session_id)},
                              method="own_game_positions", answer=code)
    except Exception as exc:                            # noqa: BLE001
        logger.warning("clock practice: try not kept (%s)", str(exc)[:160])


async def record_start(db, user_id: str, session_id: Optional[str]) -> None:
    try:
        from services.coaching_relationship import record_once
        if session_id:
            await record_once(db, user_id, TOPIC, "practice_started", SOURCE,
                              ref={"kind": "pwc_session", "id": str(session_id)},
                              method="own_game_positions")
    except Exception as exc:                            # noqa: BLE001
        logger.warning("clock practice: start not kept (%s)", str(exc)[:160])


# --------------------------------------------------------------------------
# Game Review: the clock line (9H scope item 5)
# --------------------------------------------------------------------------
# One line at the habit's move, for a game the watch judged. It comes from
# the watch's own call (coaching_relationship.chances on the games since the
# advice, independent games only), so the review and the coach never
# disagree. Each line says only what the judge checked: the clock at that
# move, and whether he lost on time. No numbers, no number words.
REVIEW_LINES = {
    ("twice_your_time", "handled"): "Your clock: they had far more time than you here, and you did not lose on time.",
    ("twice_your_time", "missed"): "Your clock: they had far more time than you here, and the clock ran out.",
    ("keep_a_third", "handled"): "Your clock: you still had a good part of your time at this move.",
    ("keep_a_third", "missed"): "Your clock: by this move most of your time was gone.",
}
REVIEW_GAME_FIELDS = {"_id": 0, "game_id": 1, "pgn": 1, "user_color": 1, "time_control": 1, "platform": 1, "rated": 1,
                      "played_at_utc": 1, "played_at": 1, "analyzed_at": 1}


def review_line(doc: Optional[Mapping[str, Any]], game: Optional[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    """Pure: {"move_number", "ply", "colour", "outcome", "text"} for this game,
    or None. `doc`: his time_management topic. None unless the topic is
    watched with a clock habit, the game was played after the advice, the
    game is independent, and it gave the habit a chance."""
    from services import coaching_relationship as cr

    if not doc or not game or not cr.on_watchlist(doc):
        return None
    habit = cr._clock_habit(TOPIC, doc)
    if not habit:
        return None
    _, since, _ = cr.split_for_watch([game], doc.get("watch") or {})
    if not since or not cr.independent_game(game):
        return None
    found = cr.chances(TOPIC, since, [], habit)
    if not found:
        return None
    chance = found[0]
    text = REVIEW_LINES.get((habit, chance["outcome"]))
    if not text:
        return None
    ply = int(chance["ply"] or 0)
    return {"move_number": (ply + 1) // 2, "ply": ply, "colour": str(game.get("user_color") or ""),
            "outcome": chance["outcome"], "text": text}


async def review_line_for(db, user_id: str, game_id: str) -> Optional[Dict[str, Any]]:
    """The clock line for one of his games. Two indexed reads: the game, and
    his time_management topic."""
    from services.coaching_relationship import COLLECTION

    game = await db.games.find_one({"game_id": game_id, "user_id": user_id}, REVIEW_GAME_FIELDS)
    if not game:
        return None
    doc = await db[COLLECTION].find_one({"user_id": user_id, "topic_key": TOPIC},
                                        {"_id": 0, "topic_key": 1, "events": 1, "watch": 1})
    return review_line(doc, game)
