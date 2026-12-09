"""The personal opening coach: one read for the /openings landing page.

T1, 2026-12-09. The page it replaces drew one card per provider opening
name. Measured that day on a real 200-game account: 111 cards, 89 of them
from a single game, 84 of those still labelled "you know / you don't know
these", one "Undefined" card, and one verified lesson split across 11
cards. Recommendations were ranked on win rate.

This module builds nothing new underneath. It reads:

  games                 the student's recent games, one family per game
  player_coach_files    the measured opening habits (opening_habits: the same
                        position, the same better move, in 3+ games, costly
                        for the student's rating band, and a choice rather
                        than a missed tactic) -- the only claim strong enough
                        to build an objective on
  user_opening_mastery  what the student has studied and practised
  the verified lessons  resolve_teachable_opening / OPENING_DATABASE

Claims it refuses to make (brief section 3):
  * no "you know / you don't know" -- familiarity is a count, nothing more
  * nothing is "recurring" or "again" from fewer than 2 games
  * results are never the reason for a recommendation
  * no family or recommendation named Undefined / Unknown / blank
  * a game counts once, in one family
"""
from __future__ import annotations

import logging
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

import chess

logger = logging.getLogger(__name__)

SCHEMA = "opening_coach.v1"

# The same window the coach file reads its opening habits from, so the
# assessment and the objective talk about the same games.
GAMES_READ = 240
# Familiarity bands are counts, named for what they are.
FAMILIAR_REGULAR = 10
FAMILIAR_OCCASIONAL = 4
# A family needs this many games before "no repeated early problem" means
# anything; below it the honest answer is "too few games".
MIN_GAMES_FOR_A_READ = 4
# Two games is the least that can be called "again".
MIN_GAMES_FOR_AGAIN = 2
RECENT_DEVELOPMENTS_SHOWN = 3
FAMILY_VARIATIONS_SHOWN = 3

_UNNAMED = re.compile(r"^\s*(undefined|unknown|none|null|other|\?+)?\s*$", re.I)
# A provider name is "<family> <variation detail>". The family ends at the
# first of these words; "Kings Pawn Opening Kings Knight Variation" is the
# Kings Pawn Opening, "Queens Pawn Opening Chigorin Variation" the Queens Pawn.
_FAMILY_END = re.compile(
    r"^(.*?\b(?:Defen[cs]e|Opening|Game|Gambit|Attack|System|Countergambit|Counter-Gambit))\b",
    re.I,
)


# ── naming and grouping ─────────────────────────────────────────────────────

def is_unnamed(name: Optional[str]) -> bool:
    text = str(name or "")
    # chess.com names a game from a set-up position "From Position - None".
    return bool(_UNNAMED.match(text)) or text.lower().startswith("from position")


def _strip_variation(name: str) -> str:
    base = name.split(":")[0].split(",")[0].strip()
    m = _FAMILY_END.match(base)
    return (m.group(1) if m else base).strip()


def family_of(opening_name: Optional[str]) -> Optional[Dict[str, Optional[str]]]:
    """One family for one provider opening name, or None when it has no name.

    A verified lesson wins: when the name resolves to a lesson, the family is
    that lesson, so every variation the lesson teaches folds into one entry.
    Otherwise the provider name loses its variation detail.
    """
    if is_unnamed(opening_name):
        return None
    name = str(opening_name).strip()
    from services.opening_library_service import (
        OPENING_DATABASE,
        match_opening_to_library,
    )
    public_key = None
    try:
        public_key = match_opening_to_library(name)
    except Exception:  # a naming failure must not take the page down
        logger.debug("[OPENING_COACH] match failed for %r", name, exc_info=True)
    if public_key and public_key in OPENING_DATABASE:
        data = OPENING_DATABASE[public_key]
        # The lesson for a family's foundation, not for one sub-line of it:
        # "Philidor Defense 3.Bc4" and "Philidor Defense" are one family.
        family_name = _strip_variation(str(data.get("name") or name))
        family_key = _slug(family_name)
        return {"family_key": family_key, "name": family_name,
                "lesson_key": public_key}
    family_name = _strip_variation(name)
    if is_unnamed(family_name):
        return None
    return {"family_key": _slug(family_name), "name": family_name,
            "lesson_key": None}


NAMING_PLIES = 24


def name_from_pgn(pgn: Optional[str]) -> Optional[str]:
    """The Lichess name of the deepest named position in the game's first
    moves. Lichess imports store no opening name at all (0 of 2,013 measured
    2026-11-25), so without this those games fell out of every family."""
    if not pgn:
        return None
    import io
    import chess.pgn
    from services.lichess_openings_local import name_for_fen
    try:
        game = chess.pgn.read_game(io.StringIO(pgn))
    except Exception:
        return None
    if game is None or game.headers.get("FEN"):
        return None
    board = game.board()
    named = None
    for i, move in enumerate(game.mainline_moves()):
        if i >= NAMING_PLIES:
            break
        board.push(move)
        hit = name_for_fen(board.fen())
        if hit:
            named = hit[0]
    return named


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower().replace("'", "")).strip("_")


def familiarity(games: int) -> str:
    if games >= FAMILIAR_REGULAR:
        return "regular"
    if games >= FAMILIAR_OCCASIONAL:
        return "occasional"
    return "rare"


def _colour(value: Any) -> Optional[str]:
    v = str(value or "").lower()
    return v if v in ("white", "black") else None


def _game_date(game: Mapping[str, Any]) -> str:
    # played_at_utc is on every game; date_played_iso is missing on every
    # Lichess import (651 of 1,068 on one account, 2026-12-09), so sorting
    # on it dropped the student's newest games out of the window.
    for field in ("played_at_utc", "date_played_iso", "imported_at"):
        value = game.get(field)
        if isinstance(value, datetime):
            value = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
            return value.isoformat()
        if value:
            return str(value)
    return ""


def group_games(games: Iterable[Mapping[str, Any]]) -> Dict[str, Any]:
    """Families per colour. Each game lands in exactly one family."""
    families: Dict[Tuple[str, str], Dict[str, Any]] = {}
    unnamed = 0
    game_family: Dict[str, Tuple[str, str]] = {}
    for g in games:
        colour = _colour(g.get("user_color"))
        if colour is None:
            continue
        fam = family_of(g.get("opening"))
        if fam is None:
            unnamed += 1
            continue
        key = (colour, fam["family_key"])
        entry = families.setdefault(key, {
            "family_key": fam["family_key"], "name": fam["name"],
            "player_color": colour, "lesson_key": fam["lesson_key"],
            "game_ids": [], "variations": Counter(), "last_played": "",
            "lessons": Counter(),
        })
        gid = g.get("game_id")
        if gid in game_family:
            continue
        game_family[gid] = key
        entry["game_ids"].append(gid)
        entry["variations"][str(g.get("opening")).strip()] += 1
        entry["last_played"] = max(entry["last_played"], _game_date(g))
        entry["lessons"][fam["lesson_key"]] += 1
    # A family links to a lesson only when most of its games resolve to that
    # lesson: "Queens Pawn Opening" games that are mostly Blackmar-Diemer
    # must not be sent to the Chigorin lesson because one of them was.
    for entry in families.values():
        lesson, n = entry["lessons"].most_common(1)[0]
        entry["lesson_key"] = lesson if lesson and n * 2 > len(entry["game_ids"]) else None
    return {"families": families, "unnamed_games": unnamed,
            "game_family": game_family}


# ── objectives from the measured habits ─────────────────────────────────────

def _habit_family(habit: Mapping[str, Any],
                  game_family: Mapping[str, Tuple[str, str]]) -> Optional[Tuple[str, str]]:
    ids = ((habit.get("measured") or {}).get("game_ids")) or []
    keys = Counter(game_family[g] for g in ids if g in game_family)
    if not keys:
        return None
    key, n = keys.most_common(1)[0]
    # Only claim a family when most of the habit's games are in it.
    return key if n * 2 > len(ids) else None


def _legal_san(fen: str, san: str) -> Optional[chess.Move]:
    try:
        board = chess.Board(fen)
        return board.parse_san(san)
    except Exception:
        return None


def habit_objective(habit: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """An objective the student can be taught, from one measured habit.

    Refuses when the position or either move is not legal on the board --
    a coach must never show an arrow it cannot play.
    """
    measured = habit.get("measured") or {}
    games = int(measured.get("games") or 0)
    if games < MIN_GAMES_FOR_AGAIN:
        return None
    fen = str(habit.get("fen") or "")
    san = str(habit.get("san") or "")
    better = str(habit.get("better_san") or "")
    played_mv = _legal_san(fen, san)
    better_mv = _legal_san(fen, better)
    if not fen or played_mv is None or better_mv is None or played_mv == better_mv:
        return None
    side = _colour(habit.get("side"))
    move_number = int(fen.split()[5]) if len(fen.split()) >= 6 else None
    # "Again" is only true of the same position. A habit groups positions
    # that share a better move's squares, which measured 2026-12-09 put a
    # move-9 middlegame beside a move-5 opening position; those are not the
    # same decision, so only the instances at the shown position count.
    target = " ".join(fen.split()[:4])
    instances = [i for i in (measured.get("instances") or [])
                 if " ".join(str(i.get("fen") or "").split()[:4]) == target]
    games = len({i.get("game_id") for i in instances})
    if games < MIN_GAMES_FOR_AGAIN:
        return None
    same_position = True
    return {
        "key": f"opening:{side}:{habit.get('line')}:{habit.get('idea')}",
        "player_color": side,
        "fen": fen,
        "move_number": move_number,
        "played_san": san,
        "better_san": better,
        "played": [chess.square_name(played_mv.from_square), chess.square_name(played_mv.to_square)],
        "better": [chess.square_name(better_mv.from_square), chess.square_name(better_mv.to_square)],
        "games": games,
        "same_position": same_position,
        "game_ids": [i.get("game_id") for i in instances],
        "instances": instances,
        "example_game_id": habit.get("game_id"),
        "review_url": habit.get("review_url"),
    }


def authored_idea_at(lesson_key: Optional[str], fen: str, move_san: str) -> Optional[str]:
    """The lesson's own explanation of `move_san`, only when the lesson
    reaches this exact position. Matching on the move alone put the idea for
    a d4 from another position under a student's d4 (seen 2026-12-09)."""
    if not lesson_key or not fen or not move_san:
        return None
    from services.opening_theory_json_service import get_all_lesson_move_paths
    target = " ".join(fen.split()[:4])
    want = _legal_san(fen, move_san)
    if want is None:
        return None
    try:
        paths = get_all_lesson_move_paths(lesson_key)
    except Exception:
        return None
    for path in paths:
        board = chess.Board()
        for step in path:
            try:
                mv = board.parse_san(str(step.get("move") or ""))
            except ValueError:
                break
            if " ".join(board.fen().split()[:4]) == target and mv == want:
                idea = str(step.get("explanation") or "").strip()
                return idea or None
            board.push(mv)
    return None


def often(games: int) -> str:
    """How often, in words. The number chooses the words; it is never shown
    (Mohit's rule for anything a player reads: no numbers, ever)."""
    return "again and again" if games >= 4 else "more than once"


def plain(text: Optional[str]) -> Optional[str]:
    """A player-facing string, or None when it would show a number or a
    square. Authored lesson ideas often name squares ("aims at f7")."""
    if not text or re.search(r"\d", text):
        return None
    return text


def _name(family_name: Optional[str]) -> str:
    return plain(family_name) or "your opening"


def _objective_text(obj: Mapping[str, Any], family_name: Optional[str],
                    idea: Optional[str]) -> Dict[str, str]:
    """Title and why, in short plain sentences. The moves are on the board
    (the played and better arrows), so the words never need to name them."""
    side = "White" if obj["player_color"] == "white" else "Black"
    name = _name(family_name)
    when = often(int(obj.get("games") or 0))
    kind = obj.get("kind") or "early_decision"
    if kind == "unexpected_reply":
        return {"title": plain(idea) or "When your opponent tries something else",
                "why": (f"In the {name} as {side}, opponents try this move. "
                        f"It has happened {when}. Your answer cost you each time. "
                        "There is a stronger answer.")}  # allow-noncentral-caption: engine fact, no chess explanation
    if kind == "after_book":
        return {"title": plain(idea) or "The moment you leave the usual moves",
                "why": (f"In the {name} as {side}, you leave our line here. "
                        f"It has happened {when}. Your move costs you. "
                        "There is a stronger one.")}  # allow-noncentral-caption: engine fact, no chess explanation
    return {"title": plain(idea) or "A better move in a familiar spot",
            "why": (f"This position comes up in your games as {side}. "
                    f"You have made the same choice {when}. "
                    "It cost you. There is a stronger move.")}  # allow-noncentral-caption: engine fact, no chess explanation


# ── objectives from the lesson tree ─────────────────────────────────────────
#
# Measured 2026-12-09 on 130 real students: the stored habits showed their
# position in 2+ games for only 4 of 50 habits, so the habit store alone gave
# 2 students an objective. Walking the student's own games against the
# lesson they play finds the two moments the brief names (section 4):
# where the student leaves familiar theory, and where the opponent does.
# Grouped by exact position and move, so "again" is always literally true.

WALK_FAMILIES = 3          # the student's most-played lesson families
WALK_GAMES_PER_FAMILY = 40
ENGINE_ROWS = 40           # plies of stored analysis read per game


def _pos(board_or_fen) -> str:
    fen = board_or_fen.fen() if isinstance(board_or_fen, chess.Board) else str(board_or_fen)
    return " ".join(fen.split()[:4])


from functools import lru_cache  # noqa: E402


@lru_cache(maxsize=128)
def lesson_index(lesson_key: str) -> Dict[str, Dict[str, Dict[str, str]]]:
    """position -> {uci: {"san", "explanation"}} for every authored step."""
    from services.opening_theory_json_service import get_all_lesson_move_paths
    index: Dict[str, Dict[str, Dict[str, str]]] = {}
    try:
        paths = get_all_lesson_move_paths(lesson_key)
    except Exception:
        return index
    for path in paths:
        board = chess.Board()
        for step in path:
            try:
                mv = board.parse_san(str(step.get("move") or ""))
            except ValueError:
                break
            index.setdefault(_pos(board), {})[mv.uci()] = {
                "san": board.san(mv), "explanation": str(step.get("explanation") or "").strip()}
            board.push(mv)
    return index


def leave_point(pgn: Optional[str], index: Mapping[str, Any], colour: str) -> Optional[Dict[str, Any]]:
    """The first move of the game that the lesson does not have, or None
    when the game stays inside the lesson until the lesson ends."""
    if not pgn or not index:
        return None
    import io
    import chess.pgn
    try:
        game = chess.pgn.read_game(io.StringIO(pgn))
    except Exception:
        return None
    if game is None or game.headers.get("FEN"):
        return None
    board = game.board()
    student = chess.WHITE if colour == "white" else chess.BLACK
    line: List[str] = []
    for move in game.mainline_moves():
        here = index.get(_pos(board))
        if here is None:
            return None  # the lesson ran out; the game never left it
        if move.uci() not in here:
            reply = None
            after = board.copy(stack=False)
            after.push(move)
            nxt = list(game.mainline_moves())[len(line) + 1:len(line) + 2]
            if nxt and nxt[0] in after.legal_moves:
                reply = after.san(nxt[0])
            return {"by": "student" if board.turn == student else "opponent",
                    "fen": board.fen(), "san": board.san(move), "line_san": list(line),
                    "authored": [v["san"] for v in here.values()],
                    "fen_after": after.fen(), "reply_san": reply}
        line.append(board.san(move))
        board.push(move)
    return None


async def _engine_rows(db, game_ids: List[str]) -> Dict[str, Dict[str, Dict[str, Any]]]:
    """game_id -> position -> stored evaluation row, for a handful of games.

    Read by id with only the first plies -- never a scan of game_analyses."""
    out: Dict[str, Dict[str, Dict[str, Any]]] = {}
    if not game_ids:
        return out
    cursor = db.game_analyses.find(
        {"game_id": {"$in": list(game_ids)}},
        {"_id": 0, "game_id": 1,
         "stockfish_analysis.move_evaluations": {"$slice": ENGINE_ROWS}})
    async for doc in cursor:
        rows = ((doc.get("stockfish_analysis") or {}).get("move_evaluations")) or []
        out[doc.get("game_id")] = {_pos(r.get("fen_before") or ""): r for r in rows
                                   if r.get("fen_before")}
    return out


def _cut_for(rating: Optional[int]) -> float:
    from services.player_coach_file import HABIT_CUT_BY_BAND, _band
    return float(HABIT_CUT_BY_BAND.get(_band(rating), HABIT_CUT_BY_BAND["1000-1399"]))


def _choice(fen: str, san: str, best: str) -> bool:
    """A missed shot or a piece left hanging is tactics, not opening knowledge."""
    from services.player_coach_file import instance_kind
    return instance_kind(fen, san, best) == "choice"


def _move_squares(fen: str, san: str) -> Optional[List[str]]:
    mv = _legal_san(fen, san)
    return [chess.square_name(mv.from_square), chess.square_name(mv.to_square)] if mv else None


async def walked_objectives(db, user_id: str, families: Mapping[Tuple[str, str], Dict[str, Any]],
                            game_date: Mapping[str, Any], rating: Optional[int]) -> List[Dict[str, Any]]:
    from services.opening_library_service import OPENING_DATABASE
    lesson_fams = sorted((f for f in families.values() if f.get("lesson_key")),
                         key=lambda f: -len(f["game_ids"]))[:WALK_FAMILIES]
    ids = [g for f in lesson_fams for g in f["game_ids"][:WALK_GAMES_PER_FAMILY]]
    if not ids:
        return []
    pgns: Dict[str, str] = {}
    async for g in db.games.find({"user_id": user_id, "game_id": {"$in": ids}},
                                 {"_id": 0, "game_id": 1, "pgn": 1}):
        pgns[g["game_id"]] = g.get("pgn")
    groups: Dict[Tuple, List[Dict[str, Any]]] = defaultdict(list)
    for fam in lesson_fams:
        canonical = (OPENING_DATABASE.get(fam["lesson_key"]) or {}).get("canonical_key") or fam["lesson_key"]
        index = lesson_index(canonical)
        for gid in fam["game_ids"][:WALK_GAMES_PER_FAMILY]:
            lp = leave_point(pgns.get(gid), index, fam["player_color"])
            if lp is None:
                continue
            lp["game_id"] = gid
            lp["family"] = fam
            lp["canonical"] = canonical
            groups[(fam["player_color"], fam["family_key"], lp["by"], _pos(lp["fen"]), lp["san"])].append(lp)
    repeated = {k: v for k, v in groups.items() if len({x["game_id"] for x in v}) >= MIN_GAMES_FOR_AGAIN}
    if not repeated:
        return []
    engine = await _engine_rows(db, sorted({x["game_id"] for v in repeated.values() for x in v}))
    cut = _cut_for(rating)
    found: List[Dict[str, Any]] = []
    for (colour, fam_key, by, _p, san), hits in repeated.items():
        first = hits[0]
        fam = first["family"]
        if by == "student":
            fen, played = first["fen"], san
        else:
            # The opponent's surprise; the student's answer is what is taught.
            fen = first["fen_after"]
            played = None
        costs, best, played_seen = [], Counter(), Counter()
        for h in hits:
            row = (engine.get(h["game_id"]) or {}).get(_pos(fen))
            if not row or row.get("is_opponent_move"):
                continue
            mv = str(row.get("move") or "")
            b = str(row.get("best_move") or "")
            cp = row.get("cp_loss")
            if not isinstance(cp, (int, float)) or not b:
                continue
            costs.append(min(float(cp), 1000.0))
            best[b] += 1
            played_seen[mv] += 1
        if len(costs) < MIN_GAMES_FOR_AGAIN:
            continue
        better = best.most_common(1)[0][0]
        if played is None:
            played = played_seen.most_common(1)[0][0]
        avg = sum(costs) / len(costs)
        if avg < cut or better == played or not _choice(fen, played, better):
            continue
        p_sq, b_sq = _move_squares(fen, played), _move_squares(fen, better)
        if not p_sq or not b_sq:
            continue
        line = list(first["line_san"]) + ([first["san"]] if by == "opponent" else [])
        kind = "after_book" if by == "student" else "unexpected_reply"
        found.append({
            "key": f"opening:{colour}:{fam_key}:{kind}:{_slug(_pos(fen))}:{_slug(san)}",
            "kind": kind,
            "player_color": colour,
            "fen": fen,
            "move_number": int(fen.split()[5]),
            "played_san": played,
            "better_san": better,
            "played": p_sq,
            "better": b_sq,
            "games": len(costs),
            "same_position": True,
            "game_ids": [h["game_id"] for h in hits],
            "instances": [{"game_id": h["game_id"], "move_number": int(fen.split()[5]), "fen": fen}
                          for h in hits],
            "example_game_id": first["game_id"],
            "review_url": f"/game/{first['game_id']}?move={int(fen.split()[5])}",
            "family": fam,
            "line_san": line,
            "opponent_san": san if by == "opponent" else None,
            "authored": first["authored"],
            "avg_cost": avg,
        })
    found.sort(key=lambda o: -(o["avg_cost"] * o["games"]))
    return found


# ── study state ─────────────────────────────────────────────────────────────

def _as_dt(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str) and value:
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            return None
    return None


def studied_state(mastery: Optional[Mapping[str, Any]], colour: str) -> Dict[str, Any]:
    m = mastery or {}
    practice = m.get("last_practice_evidence") or {}
    if practice.get("player_color") not in (None, colour):
        practice = {}
    return {
        "lesson_views": int(m.get("lesson_views") or 0),
        "assisted": int(m.get(f"{colour}_assisted_practice_completions") or 0),
        "independent": int(m.get(f"{colour}_independent_practice_completions") or 0),
        "last_studied": _as_dt(m.get("last_viewed")),
        "last_practised": _as_dt(practice.get("recorded_at")),
    }


def recommendation_status(studied: Mapping[str, Any], instance_dates: List[datetime]) -> str:
    """Where the student is on this objective. Never claims improvement.

    "practised_independently" says the student played the lesson line alone,
    not that the habit is gone; the habit is only "still_recurring" when a
    real game after the study repeated it.
    """
    touched = [d for d in (studied.get("last_studied"), studied.get("last_practised")) if d]
    if touched and any(d > max(touched) for d in instance_dates):
        return "still_recurring"
    if studied.get("independent"):
        return "practised_independently"
    if studied.get("assisted"):
        return "practised_assisted"
    if studied.get("lesson_views"):
        return "studied"
    return "new"


# ── assembly ────────────────────────────────────────────────────────────────

async def _name_unnamed(db, user_id: str, games: List[Dict[str, Any]]) -> None:
    """Fill `opening` from the moves for games stored without a name."""
    ids = [g["game_id"] for g in games if is_unnamed(g.get("opening")) and g.get("game_id")]
    if not ids:
        return
    pgns = {}
    async for g in db.games.find({"user_id": user_id, "game_id": {"$in": ids}},
                                 {"_id": 0, "game_id": 1, "pgn": 1}):
        pgns[g["game_id"]] = g.get("pgn")
    for g in games:
        if g.get("game_id") in pgns:
            g["opening"] = name_from_pgn(pgns[g["game_id"]]) or g.get("opening")
            g["opening_named_from_moves"] = True


async def _gather(db, user_id: str) -> Dict[str, Any]:
    """Everything the page and the lesson read, from one pass over the stores."""
    from services.opening_library_service import resolve_teachable_opening

    games = await db.games.find(
        # Games against the coach are practice, often from a set position;
        # the repertoire is what the student plays in real games.
        {"user_id": user_id, "platform": {"$ne": "coach"}},
        {"_id": 0, "game_id": 1, "opening": 1, "user_color": 1,
         "date_played_iso": 1, "played_at_utc": 1, "imported_at": 1,
         "user_rating": 1, "white_rating": 1, "black_rating": 1,
         "white_elo": 1, "black_elo": 1, "platform": 1},
    ).sort("played_at_utc", -1).limit(GAMES_READ).to_list(GAMES_READ)
    await _name_unnamed(db, user_id, games)
    grouped = group_games(games)
    families = grouped["families"]
    game_family = grouped["game_family"]
    game_date = {g.get("game_id"): _as_dt(_game_date(g)) for g in games}

    coach_file = await db.player_coach_files.find_one(
        {"user_id": user_id}, {"_id": 0, "openings": 1}) or {}
    habits = [h for h in (coach_file.get("openings") or []) if isinstance(h, Mapping)]

    mastery_rows = await db.user_opening_mastery.find(
        {"user_id": user_id}, {"_id": 0}).to_list(200)
    mastery_by_key: Dict[str, Mapping[str, Any]] = {}
    for row in mastery_rows:
        key = str(row.get("opening_key") or "")
        res = resolve_teachable_opening(key) if key else None
        mastery_by_key[(res or {}).get("public_lesson_key") or key] = row

    # The habits were measured over the coach file's own window, which can
    # reach games older than this page's; read those games directly so each
    # habit still has a family and dated evidence.
    habit_ids = {g for h in habits for g in (((h.get("measured") or {}).get("game_ids")) or [])}
    missing = [g for g in habit_ids if g not in game_date]
    outside_window: Dict[Tuple[str, str], Dict[str, Any]] = {}
    if missing:
        extra = await db.games.find(
            {"user_id": user_id, "game_id": {"$in": missing}},
            {"_id": 0, "game_id": 1, "opening": 1, "user_color": 1,
             "date_played_iso": 1, "played_at_utc": 1, "imported_at": 1},
        ).to_list(len(missing))
        await _name_unnamed(db, user_id, extra)
        for g in extra:
            game_date[g.get("game_id")] = _as_dt(_game_date(g))
            fam = family_of(g.get("opening"))
            colour = _colour(g.get("user_color"))
            if fam and colour:
                key = (colour, fam["family_key"])
                game_family.setdefault(g.get("game_id"), key)
                if key not in families:
                    # Named for the objective only; not counted in the
                    # repertoire, which describes this page's window.
                    outside_window.setdefault(key, {**fam, "player_color": colour,
                                                    "game_ids": []})

    # Objectives, most expensive habit first (the coach file's own order).
    objectives = []
    habits_by_family: Dict[Tuple[str, str], int] = defaultdict(int)
    for habit in habits:
        obj = habit_objective(habit)
        if obj is None:
            continue
        fam_key = _habit_family(habit, game_family)
        fam = (families.get(fam_key) or outside_window.get(fam_key)) if fam_key else None
        if fam_key:
            habits_by_family[fam_key] += 1
        obj["family"] = fam
        objectives.append(obj)

    for o in objectives:
        o["kind"] = "early_decision"
    try:
        from services.player_coach_file import _rating
        rating = _rating(games)
    except Exception:
        rating = None
    seen_positions = {_pos(o["fen"]) for o in objectives}
    for o in await walked_objectives(db, user_id, families, game_date, rating):
        if _pos(o["fen"]) in seen_positions:
            continue
        seen_positions.add(_pos(o["fen"]))
        objectives.append(o)
        fam = o.get("family") or {}
        habits_by_family[(o["player_color"], fam.get("family_key"))] += 1

    # The board plays the student's own game into the teaching position.
    wanted = {o["example_game_id"] for o in objectives[:3]
              if o.get("example_game_id") and not o.get("line_san")}
    pgns = {}
    if wanted:
        async for g in db.games.find({"user_id": user_id, "game_id": {"$in": list(wanted)}},
                                     {"_id": 0, "game_id": 1, "pgn": 1}):
            pgns[g["game_id"]] = g.get("pgn")
    for o in objectives:
        if not o.get("line_san"):
            o["line_san"] = line_to_position(pgns.get(o.get("example_game_id")), o["fen"])
    return {"games": games, "grouped": grouped, "families": families, "game_family": game_family,
            "game_date": game_date, "mastery_rows": mastery_rows, "mastery_by_key": mastery_by_key,
            "objectives": objectives, "habits_by_family": habits_by_family, "rating": rating}


async def build_opening_coach(db, user_id: str) -> Dict[str, Any]:
    from services.opening_library_service import (
        OPENING_DATABASE,
        _authored_idea_for_move,
        resolve_teachable_opening,
    )

    ctx = await _gather(db, user_id)
    games, grouped, families = ctx["games"], ctx["grouped"], ctx["families"]
    game_family, game_date = ctx["game_family"], ctx["game_date"]
    mastery_rows, mastery_by_key = ctx["mastery_rows"], ctx["mastery_by_key"]
    objectives, habits_by_family = ctx["objectives"], ctx["habits_by_family"]

    recommendation, chosen_key = _recommend(objectives, families, mastery_by_key,
                                            game_date, OPENING_DATABASE,
                                            _authored_idea_for_move,
                                            resolve_teachable_opening)

    repertoire = {"white": [], "black": []}
    for (colour, _), fam in sorted(families.items(), key=lambda kv: -len(kv[1]["game_ids"])):
        n = len(fam["game_ids"])
        studied = studied_state(mastery_by_key.get(fam["lesson_key"] or ""), colour)
        if habits_by_family.get((colour, fam["family_key"])):
            early = "one_repeated_problem" if habits_by_family[(colour, fam["family_key"])] == 1 else "repeated_problems"
        elif n >= MIN_GAMES_FOR_A_READ:
            early = "no_repeated_problem"
        else:
            early = "too_few_games"
        repertoire[colour].append({
            "family_key": fam["family_key"],
            "name": fam["name"],
            "player_color": colour,
            "games": n,
            "variations": [{"name": v, "games": c} for v, c in
                           fam["variations"].most_common(FAMILY_VARIATIONS_SHOWN)
                           if v != fam["name"]],
            "familiarity": familiarity(n),
            "early_decisions": early,
            "studied": {k: studied[k] for k in ("lesson_views", "assisted", "independent")},
            "preview_fen": _lesson_preview_fen(fam["lesson_key"]),
            "preview_line_san": _lesson_preview_line(fam["lesson_key"]),
            "lesson_key": fam["lesson_key"],
            "last_played": fam["last_played"] or None,
        })

    return {
        "schema": SCHEMA,
        "assessment": _assessment(games, families, grouped["unnamed_games"],
                                  objectives, recommendation),
        "recommendation": recommendation,
        "continue": _continue(mastery_rows, chosen_key, OPENING_DATABASE),
        "recent_developments": _recent(games, families, game_family, objectives,
                                       mastery_by_key, game_date),
        "repertoire": repertoire,
        "library": {"count": len(OPENING_DATABASE), "href": "/openings?view=library"},
        "unsupported": [
            "The coach reads your games. It does not read your own words yet.",
            "Model games are not linked to openings yet.",
        ],
    }


def watch_link(fen: Optional[str], move: Optional[str], colour: str,
               back: Optional[str]) -> Dict[str, Any]:
    """A master game that reached this position (Game Review, T1 section 8).

    Not checked here: the first lookup for a position builds the game and
    takes seconds, so the page asks `availability_url` after it renders and
    shows `href` only when that says available. `available` stays None
    ("not checked") rather than guessing either way.
    """
    if not fen:
        return {"available": False, "reason": "no position", "href": None,
                "availability_url": None}
    from urllib.parse import urlencode
    q = {"fen": fen, "color": colour}
    if move:
        q["move"] = move
    href_q = dict(q)
    if back:
        href_q["back"] = back
    return {"available": None, "reason": None,
            "href": "/watch/model?" + urlencode(href_q),
            "availability_url": "/api/coach/watch/model/availability?" + urlencode(q)}


PREVIEW_PLIES = 6
# The board draws arrows by kind; the UI maps each kind to a colour, so this
# set is closed. Tell UI AND UX before adding to it.
ARROW_KINDS = ("played", "better")


def _lesson_preview_line(lesson_key: Optional[str]) -> List[str]:
    """The lesson's first moves, legal from the start position, as SAN."""
    if not lesson_key:
        return []
    try:
        from services.opening_library_service import OPENING_DATABASE
        data = OPENING_DATABASE.get(lesson_key) or {}
        board = chess.Board()
        line = []
        for step in (data.get("main_line") or [])[:PREVIEW_PLIES]:
            san = step["move"] if isinstance(step, dict) else str(step)
            board.push_san(san)
            line.append(san)
        return line
    except Exception:
        return []


def _lesson_preview_fen(lesson_key: Optional[str]) -> Optional[str]:
    line = _lesson_preview_line(lesson_key)
    if not line:
        return None
    board = chess.Board()
    for san in line:
        board.push_san(san)
    return board.fen()


def line_to_position(pgn: Optional[str], fen: Optional[str]) -> List[str]:
    """SAN from the standard start up to (not including) the move made in
    `fen`, read from the game's own PGN. Empty when the game does not reach
    that position or starts from a set-up position -- the board then cuts
    to the FEN instead of playing in a line that never happened."""
    if not pgn or not fen:
        return []
    import io
    import chess.pgn
    try:
        game = chess.pgn.read_game(io.StringIO(pgn))
    except Exception:
        return []
    if game is None or game.headers.get("FEN"):
        return []
    target = " ".join(fen.split()[:4])
    board = game.board()
    line: List[str] = []
    if " ".join(board.fen().split()[:4]) == target:
        return line
    for move in game.mainline_moves():
        line.append(board.san(move))
        board.push(move)
        if " ".join(board.fen().split()[:4]) == target:
            return line
        if len(line) > 60:
            break
    return []


def _recommend(objectives, families, mastery_by_key, game_date, OPENING_DATABASE,
               authored_idea, resolve_teachable) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """One session. The first habit not yet put to rest, else the main opening's plans."""
    for obj in objectives:
        fam = obj.get("family")
        lesson_key = (fam or {}).get("lesson_key")
        studied = studied_state(mastery_by_key.get(lesson_key or ""), obj["player_color"])
        dates = [d for d in (game_date.get(g) for g in obj["game_ids"]) if d]
        status = recommendation_status(studied, dates)
        # Practised on its own and not seen in a game since: move on to the
        # next difficulty instead of reteaching this one.
        if status == "practised_independently":
            continue
        lesson = None
        if lesson_key:
            res = resolve_teachable(lesson_key)
            lesson = OPENING_DATABASE.get((res or {}).get("public_lesson_key") or lesson_key)
        idea = authored_idea_at(lesson.get("canonical_key"), obj["fen"], obj["better_san"]) if lesson else None
        text = _objective_text(obj, (fam or {}).get("name"), idea)
        if lesson_key and lesson:
            from urllib.parse import quote
            href = (f"/openings/{lesson_key}?player_color={obj['player_color']}"
                    f"&objective={quote(obj['key'], safe='')}")
            label = {"still_recurring": "Practise it again", "practised_assisted": "Try it without help",
                     "studied": "Practise it"}.get(status, "Start the session")
        else:
            href = obj.get("review_url")
            label = "See it in your game"
        rec = {
            "objective": {"key": obj["key"], "title": text["title"], "why": text["why"],
                          "kind": obj.get("kind") or "early_decision"},
            "opening": ({"lesson_key": lesson_key, "name": fam["name"],
                         "player_color": obj["player_color"], "family_key": fam["family_key"]}
                        if fam else None),
            "board": {"fen": obj["fen"], "orientation": obj["player_color"],
                      "line_san": obj.get("line_san") or [],
                      "better_line_san": [obj["better_san"]],
                      "arrows": [{"from": obj["played"][0], "to": obj["played"][1], "kind": "played"},
                                 {"from": obj["better"][0], "to": obj["better"][1], "kind": "better"}]},
            "evidence": _evidence(obj, game_date),
            "status": status,
            "cta": {"label": label, "href": href},
            "practice": {"play_with_coach": {"available": False, "reason": "not linked yet", "href": None},
                         "watch_with_coach": watch_link(obj["fen"], obj["better_san"],
                                                        obj["player_color"], href)},
        }
        return rec, lesson_key
    # No measured habit to work on: the student's most-played family with a
    # verified lesson, framed as its plans -- never a random library opening.
    best = None
    for (colour, _), fam in families.items():
        if not fam["lesson_key"] or len(fam["game_ids"]) < MIN_GAMES_FOR_A_READ:
            continue
        if best is None or len(fam["game_ids"]) > len(best["game_ids"]):
            best = fam
    if best is None:
        return None, None
    studied = studied_state(mastery_by_key.get(best["lesson_key"]), best["player_color"])
    status = recommendation_status(studied, [])
    side = "White" if best["player_color"] == "white" else "Black"
    return {
        "objective": {"key": f"opening:{best['player_color']}:{best['family_key']}:plans",
                      "title": f"What to aim for in the {_name(best['name'])}",
                      "why": (f"You play the {_name(best['name'])} as {side} a lot. "
                              "No early move keeps costing you there. "
                              "Next is knowing what to aim for after the first moves."),
                      "kind": "plans"},
        "opening": {"lesson_key": best["lesson_key"], "name": best["name"],
                    "player_color": best["player_color"], "family_key": best["family_key"]},
        "board": {"fen": _lesson_preview_fen(best["lesson_key"]), "orientation": best["player_color"],
                  "line_san": _lesson_preview_line(best["lesson_key"]),
                  "better_line_san": [], "arrows": []},
        "evidence": [],
        "status": status,
        "cta": {"label": "Start the session" if status == "new" else "Continue",
                "href": f"/openings/{best['lesson_key']}?player_color={best['player_color']}"},
        "practice": {"play_with_coach": {"available": False, "reason": "not linked yet", "href": None},
                     "watch_with_coach": watch_link(_lesson_preview_fen(best["lesson_key"]), None,
                                                    best["player_color"],
                                                    f"/openings/{best['lesson_key']}?player_color={best['player_color']}")},
    }, best["lesson_key"]


def _evidence(obj, game_date) -> List[Dict[str, Any]]:
    out = []
    for inst in obj["instances"]:
        gid = inst.get("game_id")
        d = game_date.get(gid)
        out.append({"game_id": gid, "date": d.date().isoformat() if d else None,
                    "move_number": inst.get("move_number"), "fen": inst.get("fen"),
                    "href": f"/game/{gid}?move={inst.get('move_number')}"})
    out.sort(key=lambda e: e["date"] or "", reverse=True)
    return out if len(out) >= MIN_GAMES_FOR_AGAIN else []


def _assessment(games, families, unnamed, objectives, rec) -> Dict[str, Any]:
    n = len(games)
    if n == 0:
        return {"headline": "Connect your games and I will read your openings.",
                "body": [], "games_read": 0,
                "uncertainty": "There are no games to read yet."}
    by_colour = Counter()
    for (colour, _), fam in families.items():
        by_colour[colour] += 1
    top = sorted(families.values(), key=lambda f: -len(f["game_ids"]))[:2]
    plays = " and ".join(f"the {_name(f['name'])} as {f['player_color'].title()}" for f in top)
    body = [f"You mostly play {plays}."] if top else []
    chosen = ((rec or {}).get("objective") or {})
    if objectives and chosen.get("kind") in ("early_decision", "after_book", "unexpected_reply"):
        head = {
            "early_decision": "One early choice keeps costing you.",
            "after_book": "One move after our line keeps costing you.",
            "unexpected_reply": "One surprise from your opponents keeps costing you.",
        }[chosen["kind"]]
        # The assessment says exactly what the recommendation rests on.
        body.append(chosen.get("why") or "")
        if len(objectives) > 1:
            body.append("There is more to work on. We take it one step at a time.")
    else:
        head = "No early move keeps costing you so far."
        body.append("This can change as you play more games.")
    uncertainty = None
    if n < 20:
        uncertainty = "You have only a few games so far. This is a first look."
    if unnamed:
        body.append("Some games had no opening name, so they are left out.")
    return {"headline": head, "body": body, "games_read": n, "uncertainty": uncertainty}


def _continue(mastery_rows, chosen_key, OPENING_DATABASE) -> Optional[Dict[str, Any]]:
    """The most recent lesson the student opened and has not yet practised."""
    best = None
    for row in mastery_rows:
        key = str(row.get("opening_key") or "")
        if not key or key == chosen_key:
            continue
        practised = any(int(row.get(f"{c}_{k}_practice_completions") or 0)
                        for c in ("white", "black") for k in ("assisted", "independent"))
        seen = _as_dt(row.get("last_viewed"))
        if practised or not seen:
            continue
        if best is None or seen > best[0]:
            best = (seen, row)
    if best is None:
        return None
    seen, row = best
    key = str(row.get("opening_key"))
    from services.opening_library_service import resolve_teachable_opening
    res = resolve_teachable_opening(key) or {}
    public = res.get("public_lesson_key") or key
    data = OPENING_DATABASE.get(public) or {}
    if not data:
        return None
    colour = str(data.get("color") or "white")
    return {"lesson_key": public, "name": data.get("name"), "player_color": colour,
            "last_seen": seen.date().isoformat(), "state": "seen_only",
            "href": f"/openings/{public}?player_color={colour}"}


def _recent(games, families, game_family, objectives, mastery_by_key, game_date) -> List[Dict[str, Any]]:
    """What the newest games changed, from stored facts only."""
    out: List[Dict[str, Any]] = []
    # A measured habit showing up again after the student studied it.
    for obj in objectives:
        fam = obj.get("family") or {}
        studied = studied_state(mastery_by_key.get(fam.get("lesson_key") or ""), obj["player_color"])
        touched = [d for d in (studied["last_studied"], studied["last_practised"]) if d]
        if not touched:
            continue
        for inst in obj["instances"]:
            d = game_date.get(inst.get("game_id"))
            if d and d > max(touched):
                out.append({"game_id": inst.get("game_id"), "date": d.date().isoformat(),
                            "family_key": fam.get("family_key"), "player_color": obj["player_color"],
                            "event": "same_decision_again", "move_number": inst.get("move_number"),
                            "fen": inst.get("fen"), "line_san": [],
                            "text": "The spot from your lesson came up again. You made the same move."})
    # A family met once in the whole window. Said as what it is -- the first
    # in these games -- since older games may hold more of it. One at most,
    # so a student who tries many lines does not get a list of novelties.
    for g in games[:20]:
        if any(e["event"] == "new_opening" for e in out):
            break
        key = game_family.get(g.get("game_id"))
        fam = families.get(key) if key else None
        if fam and len(fam["game_ids"]) == 1:
            d = game_date.get(g.get("game_id"))
            out.append({"game_id": g.get("game_id"), "date": d.date().isoformat() if d else None,
                        "family_key": fam["family_key"], "player_color": fam["player_color"],
                        "event": "new_opening", "move_number": None, "fen": None, "line_san": [],
                        "text": f"Something new: you played the {_name(fam['name'])} "
                                f"as {fam['player_color'].title()}."})
    out.sort(key=lambda e: e["date"] or "", reverse=True)
    return out[:RECENT_DEVELOPMENTS_SHOWN]


# ── the hook Home and the objective resolver read (owned by 2e) ─────────────

async def opening_hook(db, user_id: str) -> Dict[str, Any]:
    """What Home and services/coaching_objective need from the opening coach.

    It decides nothing about precedence -- coaching_objective.py is the one
    place that does. It reports:

      candidate      an opening objective that could be worked on, only when
                     it rests on the same position in 2+ real games, else None
      last_activity  the most recent opening study or practice, said as what
                     it was (seen / practised with help / practised alone),
                     never as improvement
    """
    page = await build_opening_coach(db, user_id)
    rec = page.get("recommendation") or {}
    candidate = None
    if (rec.get("objective") or {}).get("kind") == "early_decision":
        candidate = {
            "topic_key": rec["objective"]["key"],
            "what_to_do": rec["objective"]["title"],
            "why": rec["objective"]["why"],
            "status": rec.get("status"),
            "games": len(rec.get("evidence") or []),
            "href": (rec.get("cta") or {}).get("href"),
        }
    rows = await db.user_opening_mastery.find({"user_id": user_id}, {"_id": 0}).to_list(200)
    last = None
    for row in rows:
        practice = row.get("last_practice_evidence") or {}
        when = _as_dt(practice.get("recorded_at")) or _as_dt(row.get("last_viewed"))
        if not when:
            continue
        kind = ("practised_alone" if str(practice.get("status")) == "independent_practice"
                else "practised_with_help" if practice else "studied")
        if last is None or when > last["when"]:
            last = {"when": when, "lesson_key": row.get("opening_key"), "kind": kind}
    if last:
        last = {**last, "when": last["when"].isoformat()}
    return {"candidate": candidate, "last_activity": last}


async def objective_by_key(db, user_id: str, key: str) -> Optional[Dict[str, Any]]:
    """The student's own objective, rebuilt from the coach file, for the lesson.

    Returns None unless the key names a habit that still passes
    habit_objective -- a stale or forged key never reaches the board.
    """
    if not key or not str(key).startswith("opening:"):
        return None
    ctx = await _gather(db, user_id)
    for obj in ctx["objectives"]:
        if obj["key"] != key:
            continue
        if not obj.get("line_san"):
            g = await db.games.find_one({"user_id": user_id, "game_id": obj["example_game_id"]},
                                        {"_id": 0, "pgn": 1})
            obj["line_san"] = line_to_position((g or {}).get("pgn"), obj["fen"])
        return obj
    return None
