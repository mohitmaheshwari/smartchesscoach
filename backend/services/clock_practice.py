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
HOLD_MARGIN_CP, MIN_HOLDING_MOVES, FROM_MOVE, MAX_PIECES, MOVE_SECONDS.
"""
from __future__ import annotations

import io
import logging
from typing import Any, Dict, Iterable, List, Optional, Sequence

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
HOLD_MARGIN_CP = 200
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

QUESTION = "They have twice your time. Find a safe move, fast."
# Scope section 2, words only.
LINES = {
    "safe_fast": "Safe and fast. That is the habit.",
    "safe_slow": "Safe, but slow. In a game, that is where the clock goes.",
    "fast_unsafe": "Fast, but it gave the game away. Safe first, then fast.",
    "slow_unsafe": "Too slow, and not safe. Look for the quiet move that holds.",
}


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
                            "played": nxt.move.uci()})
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
    best_band = band(scored[0][1])
    holds = [uci for uci, cp in scored if band(cp) == best_band]
    # `drops`: a searched move falls out of the band, so the choice matters.
    return {"band": best_band, "holds": holds, "drops": band(scored[-1][1]) != best_band}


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
        "question": QUESTION,
        "topic_key": TOPIC,
    }


def _colour(game: Dict[str, Any]) -> chess.Color:
    c = str(game.get("user_color") or game.get("user_plays_as") or "white").lower()
    return chess.WHITE if c == "white" else chess.BLACK


async def own_games(db, user_id: str, limit: int = GAMES_READ) -> List[Dict[str, Any]]:
    """His newest games with a PGN, never a coach game."""
    cur = db.games.find(
        {"user_id": user_id, "pgn": {"$exists": True, "$ne": ""},
         "platform": {"$nin": ["coach", "chessguru"]}},
        {"_id": 0, "game_id": 1, "pgn": 1, "user_color": 1, "user_plays_as": 1, "date": 1,
         "imported_at": 1}).sort([("date", -1), ("imported_at", -1)]).limit(limit)
    return await cur.to_list(limit)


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
        for moment in clock_moments(game.get("pgn") or "", _colour(game)):
            if spent >= checks or screened >= SCREENS:
                break
            screened += 1
            if not worth_drilling(holding_moves(moment["fen"], engine, SCREEN_DEPTH)):
                continue
            spent += 1
            held = holding_moves(moment["fen"], engine)
            if worth_drilling(held):
                out.append(drill_position(user_id, game, moment, held))
                break
    return out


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
        return band(0) == held["band"]
    try:
        info = engine.analyse(board, chess.engine.Limit(depth=ENGINE_DEPTH))
    except Exception:                                   # noqa: BLE001
        return None
    return band(_side_score(info["score"], colour)) == held["band"]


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
