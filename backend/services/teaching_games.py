"""Real games that teach an idea he does not know yet
(docs/daily_coach_plan_scope.md, section 9).

Every Lichess puzzle keeps the game it came from (`game_url`), its opening
(`opening_tags`) and its ideas (`themes`). So "a game in the Italian, near your
level, decided by a fork, with you on the side that finds it" is one query.
Only that game is fetched from Lichess's public export (nothing about the
player is sent), kept in `teaching_games`, and walked through on /study/:id.
"""
from __future__ import annotations

import io
import re
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import chess
import chess.pgn

COLLECTION = "teaching_games"
OPENINGS_READ = 200
OPENINGS_TRIED = 3
IDEAS_TRIED = 4
CANDIDATES_READ = 300
GAME_AFTER_PLIES = 8
EXPORT_URL = "https://lichess.org/game/export/{gid}?evals=false&clocks=false&literate=false"
_GAME_ID = re.compile(r"lichess\.org/([A-Za-z0-9]{8})")
_TAGS: Dict[str, str] = {}


def norm(name: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(name or "").lower())


NAMING_PLIES = 20
_VARIANT_WORDS = ("from position", "chess960", "racing kings", "crazyhouse", "atomic", "horde", "antichess",
                  "king of the hill", "three-check")


def opening_name(pgn: Any) -> Optional[str]:
    """The deepest Lichess opening name his game reaches in its first moves
    (services/lichess_openings_local.py, looked up by position). Stored PGNs
    carry no opening tag, and `games.opening` is empty for most games
    (2026-11-18: 17 of Mohit's newest 200, all of them variants)."""
    from services.lichess_openings_local import name_for_fen

    try:
        game = chess.pgn.read_game(io.StringIO(str(pgn or "")))
    except Exception:
        return None
    if game is None or game.headers.get("FEN"):
        return None
    board = game.board()
    name = None
    for i, mv in enumerate(game.mainline_moves()):
        if i >= NAMING_PLIES or mv not in board.legal_moves:
            break
        board.push(mv)
        hit = name_for_fen(board.fen())
        if hit:
            name = hit[0]
    return name


def his_openings(games: Iterable[Mapping[str, Any]]) -> List[Tuple[str, str]]:
    """(opening name, his colour), most played first. Named from the moves;
    the stored `opening` is used only when the moves give nothing."""
    c: Counter = Counter()
    for g in games:
        colour = g.get("user_color")
        stored = g.get("opening") if isinstance(g.get("opening"), str) else ""
        if colour not in ("white", "black") or any(w in stored.lower() for w in _VARIANT_WORDS):
            continue
        name = opening_name(g.get("pgn")) or stored.strip()
        if name:
            c[(name, colour)] += 1
    return [k for k, _ in c.most_common()]


def tags_for(opening: str, tags_by_norm: Mapping[str, str]) -> List[str]:
    """Lichess opening tags whose name starts his opening's name, most specific
    first ("Caro Kann Defense Exchange Variation" -> Caro-Kann_Defense_Exchange_Variation,
    then Caro-Kann_Defense)."""
    mine = norm(opening)
    hits = [(len(n), tag) for n, tag in tags_by_norm.items() if n and mine.startswith(n)]
    return [tag for _, tag in sorted(hits, reverse=True)]


def solver_colour(fen: str) -> str:
    """A Lichess puzzle's FEN is before the opponent's move, so the solver is
    the side NOT to move in it."""
    return "white" if fen.split()[1] == "b" else "black"


def game_id_of(url: str) -> Optional[str]:
    m = _GAME_ID.search(str(url or ""))
    return m.group(1) if m else None


async def opening_tags(db) -> Dict[str, str]:
    if not _TAGS:
        for tag in await db.lichess_puzzles.distinct("opening_tags"):
            if isinstance(tag, str):
                _TAGS[norm(tag)] = tag
    return _TAGS


async def find_puzzle(db, theme: str, tag: str, colour: str, low: int, high: int,
                      exclude: set) -> Optional[Dict[str, Any]]:
    async for p in db.lichess_puzzles.find(
            {"opening_tags": tag, "themes": theme, "rating": {"$gte": low, "$lte": high}},
            {"_id": 0, "puzzle_id": 1, "fen": 1, "moves": 1, "game_url": 1, "rating": 1}).limit(CANDIDATES_READ):
        if p.get("puzzle_id") in exclude or not game_id_of(p.get("game_url")):
            continue
        if solver_colour(p["fen"]) == colour:
            return p
    return None


async def fetch_pgn(game_id: str) -> Optional[str]:
    import httpx

    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            r = await client.get(EXPORT_URL.format(gid=game_id),
                                 headers={"Accept": "application/x-chess-pgn", "User-Agent": "ChessGuru/1.0"})
        return r.text if r.status_code == 200 and "[Event" in r.text else None
    except Exception:
        return None


async def stored_or_fetch(db, puzzle: Mapping[str, Any], idea: Mapping[str, Any], tag: str) -> Optional[Dict[str, Any]]:
    doc = await db[COLLECTION].find_one({"puzzle_id": puzzle["puzzle_id"]}, {"_id": 0})
    if doc:
        return doc
    gid = game_id_of(puzzle.get("game_url"))
    pgn = await fetch_pgn(gid) if gid else None
    if not pgn or study(pgn, puzzle) is None:
        return None
    doc = {"puzzle_id": puzzle["puzzle_id"], "lichess_game_id": gid, "pgn": pgn, "fen": puzzle["fen"],
           "moves": puzzle["moves"], "idea": idea["key"], "theme": idea["theme"], "opening_tag": tag,
           "rating": puzzle.get("rating"), "fetched_at": datetime.now(timezone.utc)}
    await db[COLLECTION].update_one({"puzzle_id": doc["puzzle_id"]}, {"$setOnInsert": doc}, upsert=True)
    return doc


async def next_game(db, ideas: Sequence[Mapping[str, Any]], openings: Sequence[Tuple[str, str]],
                    rating: Optional[int], exclude: set) -> Optional[Dict[str, Any]]:
    """The first teaching game for the first idea that has one in his openings."""
    from services.topic_practice_themes import rating_window

    low, high = rating_window(rating)
    tags = await opening_tags(db)
    for idea in list(ideas)[:IDEAS_TRIED]:
        for opening, colour in list(openings)[:OPENINGS_TRIED]:
            for tag in tags_for(opening, tags)[:2]:
                p = await find_puzzle(db, idea["theme"], tag, colour, low, high, exclude)
                if not p:
                    continue
                doc = await stored_or_fetch(db, p, idea, tag)
                if doc:
                    return {"puzzle_id": doc["puzzle_id"], "idea": idea, "opening": tag.replace("_", " ")}
    return None


# --------------------------------------------------------------------------
# The study page
# --------------------------------------------------------------------------
def _moves(raw: Any) -> List[str]:
    return raw.split() if isinstance(raw, str) else list(raw or ())


_NAME = {chess.PAWN: "pawn", chess.KNIGHT: "knight", chess.BISHOP: "bishop",
         chess.ROOK: "rook", chess.QUEEN: "queen", chess.KING: "king"}
_VALUE = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 0}
_SIDE = {chess.WHITE: "White", chess.BLACK: "Black"}


def _hits(board: chess.Board, sq: int) -> List[int]:
    """Squares of enemy pieces the piece on `sq` attacks that are worth
    attacking: the king, a piece worth at least as much as the attacker, or an
    undefended piece. Read off the board, so every sentence built on it is true."""
    piece = board.piece_at(sq)
    if piece is None:
        return []
    out = []
    for t in board.attacks(sq):
        p = board.piece_at(t)
        if p is None or p.color == piece.color or p.piece_type == chess.PAWN:
            continue
        if (p.piece_type == chess.KING or _VALUE[p.piece_type] >= _VALUE[piece.piece_type]
                or not board.is_attacked_by(p.color, t)):
            out.append(t)
    return sorted(out, key=lambda t: (board.piece_at(t).piece_type != chess.KING, -_VALUE[board.piece_at(t).piece_type]))


def _the(board: chess.Board, sq: int) -> str:
    return f"the {_NAME[board.piece_at(sq).piece_type]} on {chess.square_name(sq)}"


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def _behind(board: chess.Board, sq: int, target: int) -> Optional[int]:
    """For a long-range piece on `sq` attacking `target`: the next piece on the
    same line beyond the target, when it belongs to the target's side and is
    not a pawn. That is the skewer (king in front) or the pin (piece behind)."""
    piece = board.piece_at(sq)
    if piece is None or piece.piece_type not in (chess.BISHOP, chess.ROOK, chess.QUEEN):
        return None
    df = (chess.square_file(target) > chess.square_file(sq)) - (chess.square_file(target) < chess.square_file(sq))
    dr = (chess.square_rank(target) > chess.square_rank(sq)) - (chess.square_rank(target) < chess.square_rank(sq))
    f, r = chess.square_file(target) + df, chess.square_rank(target) + dr
    while 0 <= f < 8 and 0 <= r < 8:
        p = board.piece_at(chess.square(f, r))
        if p is not None:
            owner = board.piece_at(target).color
            return chess.square(f, r) if p.color == owner and p.piece_type != chess.PAWN else None
        f, r = f + df, r + dr
    return None


def explain_line(pause_fen: str, solution: Sequence[str]) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    """One plain sentence per move of the idea's line, and what the line won.

    The study page showed the line with no words (Mohit, 2026-12-08, on the
    fork page that ended "That is the idea at work."). Each sentence is a fact
    of the board after that move: what it takes, what it attacks (and what
    stands behind that on the same line), which of its own pieces it uncovers,
    whether the other side moved an attacked piece away. No engine, no model."""
    board = chess.Board(pause_fen)
    solver = board.turn
    won: List[str] = []
    lost = 0
    gained = 0
    steps: List[Dict[str, Any]] = []
    last_hits: List[int] = []
    for i, san in enumerate(solution):
        try:
            mv = board.parse_san(san)
        except ValueError:
            break
        side = board.turn
        mover = board.piece_at(mv.from_square)
        cap_sq = mv.to_square
        if board.is_en_passant(mv):
            cap_sq = chess.square(chess.square_file(mv.to_square), chess.square_rank(mv.from_square))
        captured = board.piece_at(cap_sq)
        was_check = board.is_check()
        threatened_before = mv.from_square in last_hits
        taken_text = _the(board, cap_sq) if captured else None
        others_before = {q: set(_hits(board, q)) for q in board.pieces(chess.KNIGHT, side) | board.pieces(chess.BISHOP, side)
                         | board.pieces(chess.ROOK, side) | board.pieces(chess.QUEEN, side) if q != mv.from_square}
        board.push(mv)
        to = chess.square_name(mv.to_square)
        name = _NAME[(board.piece_at(mv.to_square) or mover).piece_type]
        hits = _hits(board, mv.to_square)
        if side == solver and captured and i == len(solution) - 1 and not board.is_check():
            # The closing capture: what it takes is the point. A fresh attack
            # after the line is over only pulls the eye off the result.
            hits = []
        arrows = [[to, chess.square_name(t)] for t in hits]
        parts: List[str] = []
        if side == solver:
            lead = f"The {name} on {to}" if not captured else f"Now the {name}"
            if captured:
                gained += _VALUE[captured.piece_type]
                won.append(taken_text)
                parts.append(f"{_SIDE[side]} takes {taken_text}.")
            if mv.promotion:
                parts.append(f"The pawn becomes a {_NAME[mv.promotion]}.")
            king_hit = bool(hits) and board.piece_at(hits[0]).piece_type == chess.KING
            if board.is_checkmate():
                parts.append("Checkmate.")
            elif len(hits) >= 2:
                names = [_the(board, t) for t in hits]
                if king_hit:
                    parts.append(f"{lead} gives check and attacks {names[1]} at once.")
                else:
                    parts.append(f"{lead} attacks {names[0]} and {names[1]} at once.")
            elif len(hits) == 1:
                back = _behind(board, mv.to_square, hits[0])
                if king_hit:
                    parts.append(f"{lead} gives check.")
                    if back is not None:
                        parts.append(f"{_cap(_the(board, back))} stands behind the king on the same line.")
                        arrows.append([chess.square_name(hits[0]), chess.square_name(back)])
                else:
                    tail = f", with {_the(board, back)} behind it" if back is not None else ""
                    parts.append(f"{lead} attacks {_the(board, hits[0])}{tail}.")
            # A piece of his own that the move uncovered.
            for q, was in others_before.items():
                p = board.piece_at(q)
                if p is None or p.color != side:
                    continue
                fresh = [t for t in _hits(board, q) if t not in was and mv.from_square in chess.SquareSet(chess.between(q, t))]
                if fresh:
                    t = fresh[0]
                    what = "gives check" if board.piece_at(t).piece_type == chess.KING else f"attacks {_the(board, t)}"
                    parts.append(f"Moving it uncovers {_the(board, q)}, which now {what}.")
                    arrows.append([chess.square_name(q), chess.square_name(t)])
                    hits = hits + [t]
                    break
            if not parts:
                parts.append(f"{_SIDE[side]} answers the check." if was_check else f"{_SIDE[side]} plays {san}.")
            last_hits = hits
        else:
            if captured:
                lost += _VALUE[captured.piece_type]
                parts.append(f"{_SIDE[side]} takes {taken_text}.")
            elif was_check:
                parts.append(f"{_SIDE[side]} has to answer the check.")
            elif threatened_before:
                parts.append(f"{_SIDE[side]} saves the {name}. It goes to {to}.")
            else:
                parts.append(f"{_SIDE[side]} plays {san}.")
            if mv.promotion:
                parts.append(f"The pawn becomes a {_NAME[mv.promotion]}.")
            if board.is_check():
                parts.append(f"{_SIDE[side]} gives check.")
            left = [t for t in last_hits if t != mv.from_square and board.piece_at(t)
                    and board.piece_at(t).color == side and board.piece_at(t).piece_type != chess.KING
                    and board.is_attacked_by(solver, t)]
            if left and not captured:
                parts.append(f"{_cap(_the(board, left[0]))} is still attacked.")
            last_hits = []
        steps.append({"san": san, "from": chess.square_name(mv.from_square), "to": to,
                      "side": "white" if side == chess.WHITE else "black",
                      "note": " ".join(parts), "arrows": arrows if side == solver else []})
    if board.is_checkmate() and board.turn != solver:
        outcome = f"{_SIDE[solver]} gives checkmate."
    elif won and lost == 0:
        outcome = f"{_SIDE[solver]} wins {' and '.join(won)}, and gives nothing back."
    elif gained > lost:
        outcome = f"After the trades, {_SIDE[solver]} is ahead in material."
    else:
        outcome = None
    return steps, outcome


def study(pgn: str, puzzle: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The walk-through: the game's moves up to the moment (ending with the
    opponent's move that allowed it), the pause position, the idea's line,
    and what was really played. None when the game does not reach the puzzle."""
    game = chess.pgn.read_game(io.StringIO(pgn))
    if game is None or game.headers.get("FEN") or game.headers.get("Variant", "Standard") != "Standard":
        return None
    target = chess.Board(puzzle["fen"])
    key = (target.board_fen(), target.turn)
    board = game.board()
    before: List[str] = []
    mainline = list(game.mainline_moves())
    at = None
    for i, mv in enumerate(mainline):
        if (board.board_fen(), board.turn) == key:
            at = i
            break
        before.append(board.san(mv))
        board.push(mv)
    if at is None:
        return None
    line = _moves(puzzle.get("moves"))
    if len(line) < 2:
        return None
    setup = chess.Move.from_uci(line[0])
    if setup not in board.legal_moves:
        return None
    before.append(board.san(setup))
    board.push(setup)
    pause_fen = board.fen()
    solution: List[str] = []
    b = board.copy()
    for u in line[1:]:
        mv = chess.Move.from_uci(u)
        if mv not in b.legal_moves:
            break
        solution.append(b.san(mv))
        b.push(mv)
    actual: List[str] = []
    b = board.copy()
    for mv in mainline[at + 1: at + 1 + GAME_AFTER_PLIES]:
        if mv not in b.legal_moves:
            break
        actual.append(b.san(mv))
        b.push(mv)
    h = game.headers
    steps, outcome = explain_line(pause_fen, solution)
    return {
        "moves_before": before, "pause_fen": pause_fen, "solver": solver_colour(puzzle["fen"]),
        "solution": solution, "solution_steps": steps, "outcome": outcome, "game_after": actual, "found_in_game": bool(actual) and actual[0] == (solution or [None])[0],
        "result": h.get("Result"), "opening": h.get("Opening"),
        "white_rating": h.get("WhiteElo"), "black_rating": h.get("BlackElo"),
    }


async def study_payload(db, puzzle_id: str) -> Optional[Dict[str, Any]]:
    from services.topic_practice_themes import daily_themes

    doc = await db[COLLECTION].find_one({"puzzle_id": puzzle_id}, {"_id": 0})
    if not doc:
        return None
    s = study(doc["pgn"], doc)
    if s is None:
        return None
    idea = daily_themes().get(doc.get("idea")) or {}
    c = await contrast_for(db, doc, compute=False)
    contrast = {**c, **contrast_words(c, s["solver"])} if c else None
    return {**s, "puzzle_id": puzzle_id, "position_id": f"lichess_puzzles:{puzzle_id}", "topic": f"study-{puzzle_id}",
            "idea_title": idea.get("title"), "idea_text": idea.get("idea"), "contrast": contrast}


# --------------------------------------------------------------------------
# When the idea would not work (chessguru_tasks/CURRICULUM/scope.md, §3)
# --------------------------------------------------------------------------
# The same game, but the opponent plays a sound move instead of the one that
# allowed the idea. If the engine confirms the idea's first move then fails,
# the student is asked whether it would still work, and shown why not. Every
# move and verdict comes from the engine; the words are fixed templates.
CONTRAST_VERSION = 1
CONTRAST_DEPTH = 14
CONTRAST_CANDIDATES = 3
CONTRAST_SOUND_WITHIN = 100   # the defence is no worse than this for the defender (cp)
CONTRAST_NOT_WINNING = 60     # after the idea move the solver is at most this well off (cp)
CONTRAST_DROP = 150           # and at least this much worse than his best there (cp)
REPLY_PLIES = 3
_VALUES = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9}


def _material(board: chess.Board, colour: bool) -> int:
    return sum(v * (len(board.pieces(p, colour)) - len(board.pieces(p, not colour))) for p, v in _VALUES.items())


def contrast_inputs(pgn: str, puzzle: Mapping[str, Any]) -> Optional[Tuple[chess.Board, chess.Move, chess.Move]]:
    """(position before the opponent's mistake, the mistake, the idea's first
    move), or None when the game does not reach the puzzle."""
    game = chess.pgn.read_game(io.StringIO(pgn))
    if game is None or game.headers.get("FEN"):
        return None
    target = chess.Board(puzzle["fen"])
    key = (target.board_fen(), target.turn)
    board = game.board()
    for mv in game.mainline_moves():
        if (board.board_fen(), board.turn) == key:
            break
        board.push(mv)
    else:
        return None
    line = _moves(puzzle.get("moves"))
    if len(line) < 2:
        return None
    mistake, idea = chess.Move.from_uci(line[0]), chess.Move.from_uci(line[1])
    if mistake not in board.legal_moves:
        return None
    after = board.copy()
    after.push(mistake)
    if idea not in after.legal_moves:
        return None
    return board, mistake, idea


def _cp(info: Mapping[str, Any], colour: bool) -> int:
    return int(info["score"].pov(colour).score(mate_score=10000))


def find_contrast(engine, before: chess.Board, mistake: chess.Move, idea: chess.Move,
                  depth: int = CONTRAST_DEPTH) -> Optional[Dict[str, Any]]:
    """The engine part. `engine` is a python-chess engine (or a stand-in with
    `analyse`). Returns the contrast, or None when no sound defence makes the
    idea fail, in which case the step is skipped and nothing is said."""
    import chess.engine

    limit = chess.engine.Limit(depth=depth)
    defender = before.turn
    solver = not defender
    lines = engine.analyse(before, limit, multipv=CONTRAST_CANDIDATES + 1)
    lines = lines if isinstance(lines, list) else [lines]
    best_for_defender = _cp(lines[0], defender) if lines else None
    for line in lines:
        pv = line.get("pv") or []
        if not pv or pv[0] == mistake or best_for_defender is None:
            continue
        if best_for_defender - _cp(line, defender) > CONTRAST_SOUND_WITHIN:
            continue
        b2 = before.copy()
        b2.push(pv[0])
        if idea not in b2.legal_moves:
            continue
        best_here = _cp(engine.analyse(b2, limit), solver)
        b3 = b2.copy()
        b3.push(idea)
        info = engine.analyse(b3, limit)
        after_idea = _cp(info, solver)
        if after_idea > CONTRAST_NOT_WINNING or best_here - after_idea < CONTRAST_DROP:
            continue
        reply = []
        b4 = b3.copy()
        for mv in (info.get("pv") or [])[:REPLY_PLIES]:
            if mv not in b4.legal_moves:
                break
            reply.append(b4.san(mv))
            b4.push(mv)
        if not reply:
            continue
        gained = _material(b4, solver) - _material(b2, solver)
        return {"version": CONTRAST_VERSION, "fen": b2.fen(), "before_fen": before.fen(),
                "defence": before.san(pv[0]), "mistake": before.san(mistake), "idea": b2.san(idea),
                "reply": reply, "material": "loses" if gained < 0 else "nothing" if gained == 0 else "some"}
    return None


def contrast_words(c: Mapping[str, Any], solver: str) -> Dict[str, str]:
    """Fixed English around the engine's facts. No numbers."""
    side = "Black" if solver == "white" else "White"
    me = "White" if solver == "white" else "Black"
    tail = {"loses": f" {me} would lose material.", "nothing": f" {me} would win nothing."}.get(c["material"], "")
    return {
        "question": f"Suppose {side} had played {c['defence']} instead of {c['mistake']}. Would {c['idea']} still work?",
        "answer": f"No. After {c['defence']}, {c['idea']} runs into {c['reply'][0]}. It no longer wins.{tail}",
        "lesson": f"It worked in the game only because {c['mistake']} allowed it. Before you play an idea, "
                  f"check what your opponent's last move changed.",
    }


def compute_contrast(pgn: str, puzzle: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """Open the engine once and look for the contrast. Blocking: run it in a thread."""
    import chess.engine

    from config import STOCKFISH_PATH

    inputs = contrast_inputs(pgn, puzzle)
    if not inputs:
        return None
    with chess.engine.SimpleEngine.popen_uci(STOCKFISH_PATH) as engine:
        return find_contrast(engine, *inputs)


_CONTRAST_JOBS: Dict[str, Any] = {}


async def contrast_for(db, doc: Mapping[str, Any], compute: bool = True) -> Optional[Dict[str, Any]]:
    """The stored contrast for a teaching game, computed once and kept on the
    game ({"version", "none": True} when there is none, so it is not retried).

    compute=False (the study page's own request): never search on a web
    request. When nothing is stored yet, the step is skipped on this open and
    the search is queued in the background; the next open shows it."""
    import asyncio
    import logging

    kept = doc.get("contrast")
    if isinstance(kept, Mapping) and kept.get("version") == CONTRAST_VERSION:
        return None if kept.get("none") else dict(kept)
    if not compute:
        pid = str(doc.get("puzzle_id") or "")
        if pid and pid not in _CONTRAST_JOBS:
            task = asyncio.create_task(contrast_for(db, doc, compute=True))
            _CONTRAST_JOBS[pid] = task
            task.add_done_callback(lambda _t, k=pid: _CONTRAST_JOBS.pop(k, None))
        return None
    try:
        c = await asyncio.to_thread(compute_contrast, doc["pgn"], doc)
    except Exception:
        logging.getLogger(__name__).exception("contrast failed for %s", doc.get("puzzle_id"))
        return None
    await db[COLLECTION].update_one({"puzzle_id": doc["puzzle_id"]},
                                    {"$set": {"contrast": c or {"version": CONTRAST_VERSION, "none": True}}})
    return c
