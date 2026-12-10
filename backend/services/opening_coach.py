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
from functools import lru_cache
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


@lru_cache(maxsize=1)
def _first_moved_by() -> Dict[str, str]:
    """opening name -> the side whose move first reaches it (Lichess's list)."""
    import json
    from services.lichess_openings_local import DATA
    best: Dict[str, Tuple[int, str]] = {}
    for o in json.loads(DATA.read_text(encoding="utf-8"))["openings"]:
        key, plies = _slug(o["name"]), int(o["plies"])
        if key not in best or plies < best[key][0]:
            best[key] = (plies, "white" if plies % 2 else "black")
    return {k: v[1] for k, v in best.items()}


@lru_cache(maxsize=2048)
def opening_side(name: Optional[str]) -> Optional[str]:
    """The colour that chooses this opening, or None when both sides build it.

    Read off the name where the name says it, else off the move that reaches
    it. "Scandinavian Defense" is Black's choice, so a student with White
    meets it; nobody alone chooses the Four Knights.
    """
    text = str(name or "").lower()
    if re.search(r"\bdefen[cs]e$", text):
        return "black"
    if re.search(r"\b(opening|attack|system)$", text):
        return "white"
    try:
        side = _first_moved_by().get(_slug(text))
    except Exception:
        return None
    if side is None:  # "Sicilian Najdorf" is the Sicilian Defense
        side = _first_moved_by().get(_slug(f"{text.split(' ')[0]} defense"))
    return None if side == "black" and text.endswith("game") else side


def chosen_by(fam: Mapping[str, Any]) -> Optional[str]:
    """"you", "opponent", or None when it is not one side's choice."""
    side = opening_side(fam.get("name"))
    return None if side is None else "you" if side == fam.get("player_color") else "opponent"


def _verb(fam: Mapping[str, Any]) -> str:
    return {"you": "play", "opponent": "face"}.get(chosen_by(fam), "get")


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


_OTHER_VOICE = re.compile(r"\b(they|them|their|black|white|opponent)\b", re.I)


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
                # The lesson speaks from its own side of the board: to a
                # student on the other side, "they defend the pawn" names
                # their own move as the opponent's.
                return idea if idea and not _OTHER_VOICE.search(idea) else None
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


_PIECE = {chess.PAWN: "pawn", chess.KNIGHT: "knight", chess.BISHOP: "bishop",
          chess.ROOK: "rook", chess.QUEEN: "queen", chess.KING: "king"}
_MINOR_HOME = {chess.WHITE: {chess.KNIGHT: (chess.B1, chess.G1), chess.BISHOP: (chess.C1, chess.F1)},
               chess.BLACK: {chess.KNIGHT: (chess.B8, chess.G8), chess.BISHOP: (chess.C8, chess.F8)}}
_CENTRE = (chess.D4, chess.E4, chess.D5, chess.E5)


def _under_fire(board: chess.Board, colour: bool) -> Dict[int, int]:
    """square -> number of guards, for pieces attacked more often than guarded."""
    out: Dict[int, int] = {}
    for sq, piece in board.piece_map().items():
        if piece.color != colour or piece.piece_type == chess.KING:
            continue
        hit, guard = len(board.attackers(not colour, sq)), len(board.attackers(colour, sq))
        if hit > guard:
            out[sq] = guard
    return out


def teaching_point(fen: str, played_san: str, better_san: str) -> Optional[Dict[str, str]]:
    """The idea behind the stronger move, read off the board.

    Without this every student was told the same thing ("a better move in a
    familiar spot") whatever their mistake. Each sentence is a plain fact
    about the two moves: which piece moved, whether it was already out, what
    stands attacked. Which move is stronger is the engine's word; no reason
    beyond the board fact is claimed. None when no such fact applies.
    """
    played, better = _legal_san(fen, played_san), _legal_san(fen, better_san)
    if played is None or better is None or played == better:
        return None
    board = chess.Board(fen)
    me = board.turn
    p_type, b_type = board.piece_type_at(played.from_square), board.piece_type_at(better.from_square)
    p_name, b_name = _PIECE[p_type], _PIECE[b_type]
    home = _MINOR_HOME[me]
    develops = better.from_square in home.get(b_type, ())
    brings = f"The stronger move brings out your {b_name}."  # allow-noncentral-caption: board fact
    if board.is_castling(better):
        if p_type == chess.QUEEN:
            return {"title": "Castle first, then bring the queen",
                    "why": "You move the queen here. The stronger move is to castle."}  # allow-noncentral-caption: board fact
        return {"title": "Get your king safe first",
                "why": f"You move a {p_name} here. The stronger move is to castle."  # allow-noncentral-caption: board fact
                if p_type != chess.KING else "The stronger move is to castle."}  # allow-noncentral-caption: board fact
    before = _under_fire(board, me)
    if before:
        after_played, after_better = board.copy(stack=False), board.copy(stack=False)
        after_played.push(played)
        after_better.push(better)
        left, fixed = _under_fire(after_played, me), _under_fire(after_better, me)
        # A piece the stronger move saves and the played move leaves there.
        saved = [sq for sq in before
                 if sq in left and sq not in fixed and sq != played.from_square
                 and sq != played.to_square]
        if saved:
            sq = max(saved, key=lambda q: (board.piece_type_at(q), -q))
            name = _PIECE[board.piece_type_at(sq)]
            danger = (f"Your {name} is under attack and has no guard."
                      if before[sq] == 0 else f"Your {name} has more attackers than guards.")
            fixes = (f"The stronger move brings out your {b_name} and fixes it."  # allow-noncentral-caption: board fact
                     if develops else "The stronger move fixes it.")  # allow-noncentral-caption: board fact
            return {"title": "Look at what is under attack",
                    "why": f"{danger} Your move leaves it that way. {fixes}"}
    if develops:
        if p_type in home and played.from_square not in home[p_type]:
            return {"title": "Bring out a new piece first",
                    "why": f"You move a {p_name} that is already out. {brings}"}
        if p_type == chess.QUEEN:
            return {"title": "Pieces first, then the queen",
                    "why": f"You move the queen here. {brings}"}
        if p_type == chess.PAWN:
            return {"title": "Bring out a piece, not a pawn",
                    "why": f"You move a pawn here. {brings}"}
        if p_type in home and p_type != b_type:
            return {"title": "Choose which piece comes out first",
                    "why": f"You bring out a {p_name} here. {brings}"}
    if played.from_square == better.from_square:
        return {"title": "Right piece, better square",
                "why": f"Your {p_name} is the right piece to move. It has a stronger square."}  # allow-noncentral-caption: engine fact
    if b_type == chess.PAWN and better.to_square in _CENTRE:
        return {"title": "Fight for the centre",
                "why": "The stronger move is a pawn move in the centre."}  # allow-noncentral-caption: board fact
    return None


_VALUE = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5,
          chess.QUEEN: 9, chess.KING: 100}


def what_you_did(fen: str, played_san: str, games: int = 0) -> Optional[str]:
    """"You put your bishop on f5 here, more than once." """
    mv = _legal_san(fen, played_san)
    if mv is None:
        return None
    board = chess.Board(fen)
    piece = _PIECE[board.piece_type_at(mv.from_square)]
    if board.is_castling(mv):
        did = "You castled here"
    elif board.is_capture(mv):
        taken = "pawn" if board.is_en_passant(mv) else _PIECE[board.piece_type_at(mv.to_square)]
        did = f"You took a {taken} with your {piece} here"
    else:
        did = f"You put your {piece} on {chess.square_name(mv.to_square)} here"
    return f"{did}, {often(games)}." if games >= MIN_GAMES_FOR_AGAIN else f"{did}."


def _safe_at(board: chess.Board, square: int) -> bool:
    """Would taking the piece on this square lose for the side to move? True
    when nothing can take it, or only something worth more that is then
    taken back."""
    worth = _VALUE[board.piece_type_at(square)]
    for m in board.legal_moves:
        if m.to_square != square:
            continue
        if _VALUE[board.piece_type_at(m.from_square)] <= worth:
            return False
        after = board.copy(stack=False)
        after.push(m)
        if not any(r.to_square == square for r in after.legal_moves):
            return False
    return True


def _hits(board: chess.Board, square: int) -> List[int]:
    """What the piece on `square` really threatens: something worth more than
    itself, or something nothing guards. The king is a check, not a capture."""
    piece = board.piece_at(square)
    out = []
    for sq in board.attacks(square):
        target = board.piece_at(sq)
        if target is None or target.color == piece.color or target.piece_type == chess.KING:
            continue
        if board.is_pinned(piece.color, square) and sq not in board.pin(piece.color, square):
            continue
        if (_VALUE[target.piece_type] > _VALUE[piece.piece_type]
                or not board.attackers(target.color, sq)):
            out.append(sq)
    return out


def _reply_fact(fen: str, move_san: str, reply_san: str) -> Optional[Tuple[str, str, str, str]]:
    """(identity, sentence, type, piece) for what one reply does after one
    move, when the board alone proves it. None when it does not."""
    mv = _legal_san(fen, move_san)
    if mv is None:
        return None
    board = chess.Board(fen)
    took = board.is_capture(mv)
    board.push(mv)
    try:
        reply = board.parse_san(reply_san)
    except ValueError:
        return None
    hitter_type = board.piece_type_at(reply.from_square)
    hitter = _PIECE[hitter_type]
    lost = board.piece_type_at(reply.to_square) if board.is_capture(reply) else None
    castles, promotes = board.is_castling(reply), reply.promotion
    board.push(reply)
    if board.is_checkmate():
        return ("mate", "Then your opponent has checkmate.", "mate", "king")
    if castles or promotes:
        return None
    to = reply.to_square
    def on(sq):
        # A piece they did not just move is named by its square, so it is
        # clear which one.
        return "" if sq == mv.to_square else f" on {chess.square_name(sq)}"
    if lost is not None:
        # A trade is not a loss: skip it when our move had just taken
        # something, unless what they take is guarded by nothing at all and
        # worth more than any of that -- which this cannot prove, so it is out.
        if took:
            return None
        if _safe_at(board, to):
            return (f"takes:{to}", f"Then your opponent takes your {_PIECE[lost]}{on(to)} for free.",
                    "takes", _PIECE[lost])
        if _VALUE[lost] > _VALUE[hitter_type]:
            return (f"takes:{to}",
                    f"Then your opponent takes your {_PIECE[lost]}{on(to)} with a {hitter}.",
                    "takes", _PIECE[lost])
        return None
    if not _safe_at(board, to):
        return None
    hits = sorted(_hits(board, to), key=lambda sq: -_VALUE[board.piece_type_at(sq)])
    if hits and board.piece_type_at(hits[0]) != chess.PAWN:
        # A pawn beside a piece is not "two pieces at once".
        hits = [sq for sq in hits if board.piece_type_at(sq) != chess.PAWN]
    where = f"Then the {hitter} on {chess.square_name(to)}"
    if len(hits) >= 2:
        a, b = (_PIECE[board.piece_type_at(sq)] for sq in hits[:2])
        both = f"two of your {a}s" if a == b else f"your {a} and your {b}"
        return (f"hits:{to}:{hits[0]}:{hits[1]}", f"{where} hits {both}.", "fork", a)
    if len(hits) == 1:
        name = _PIECE[board.piece_type_at(hits[0])]
        check = "gives check and " if board.is_check() else ""
        return (f"hits:{to}:{hits[0]}", f"{where} {check}hits your {name}{on(hits[0])}.", "hits", name)
    return None


def what_it_allows(fen: str, played_san: str, better_san: str,
                   reply_san: Optional[str]) -> Optional[str]:
    """What the engine's reply does to the student, only when the board proves
    it, and only when the stronger move would not have allowed the same thing:
    a threat that is there either way is not what this move allowed."""
    fact = allowed_fact(fen, played_san, better_san, reply_san)
    return fact["text"] if fact else None


def allowed_fact(fen: str, played_san: str, better_san: str,
                 reply_san: Optional[str]) -> Optional[Dict[str, str]]:
    """`what_it_allows` with what kind of thing it is, and to which piece."""
    if not reply_san:
        return None
    fact = _reply_fact(fen, played_san, reply_san)
    if fact is None:
        return None
    same = _reply_fact(fen, better_san, reply_san)
    if same and same[0] == fact[0]:
        return None
    out = {"text": fact[1], "type": fact[2], "piece": fact[3]}
    if fact[2] in ("takes", "hits"):
        square = int(fact[0].split(":")[-1])
        if _keeps_safe(fen, played_san, better_san, square):
            # The piece they just moved is safe by not moving it, which says
            # little; a piece left behind is saved by the better move.
            out["keeps"] = "moved" if square == _legal_san(fen, played_san).to_square else "left"
    return out


def better_words(fen: str, played_san: str, better_san: str, line_san=None,
                 allowed: Optional[Mapping[str, Any]] = None) -> Optional[str]:
    """What the better move is for, said so that it answers what the student's
    own move let happen."""
    fact = better_fact(fen, played_san, better_san, line_san)
    keeps = (allowed or {}).get("keeps")
    if keeps == "left" or (keeps and (not fact or fact["type"] in ("move", "capture", "saved"))):
        return "The better move keeps it safe."  # allow-noncentral-caption: board fact
    return fact["text"] if fact else None


def _keeps_safe(fen: str, played_san: str, better_san: str, square: int) -> bool:
    """After the stronger move, is the piece the reply went for really safe:
    nothing takes it for free, and nothing cheaper takes it at all?"""
    played, better = _legal_san(fen, played_san), _legal_san(fen, better_san)
    board = chess.Board(fen)
    # Where that piece stands before either move.
    origin = played.from_square if played and square == played.to_square else square
    if better is None or board.color_at(origin) != board.turn:
        return False
    worth = _VALUE[board.piece_type_at(origin)]
    now = better.to_square if better.from_square == origin else origin
    board.push(better)
    for m in list(board.legal_moves):
        if m.to_square != now or not board.is_capture(m):
            continue
        if _VALUE[board.piece_type_at(m.from_square)] < worth:
            return False
        after = board.copy(stack=False)
        after.push(m)
        if not any(r.to_square == now for r in after.legal_moves):
            return False
    return True


def _last_move(line_san: Optional[Iterable[str]], fen: str) -> Optional[Tuple[int, bool]]:
    """(square, was a capture) of the move that led to `fen`, or None when
    the line is not known to end there."""
    board, last = chess.Board(), None
    try:
        for san in line_san or ():
            mv = board.parse_san(san)
            last = (mv.to_square, board.is_capture(mv))
            board.push(mv)
    except ValueError:
        return None
    return last if last and _pos(board) == _pos(fen) else None


def what_better_does(fen: str, played_san: Optional[str], better_san: str,
                     line_san: Optional[Iterable[str]] = None) -> Optional[str]:
    """What the stronger move is for, as a fact about the board."""
    fact = better_fact(fen, played_san, better_san, line_san)
    return fact["text"] if fact else None


def _material(board: chess.Board, colour: bool) -> int:
    return sum(_VALUE[p.piece_type] for p in board.piece_map().values()
               if p.color == colour and p.piece_type != chess.KING)


def better_fact(fen: str, played_san: Optional[str], better_san: str,
                line_san: Optional[Iterable[str]] = None) -> Optional[Dict[str, str]]:
    """`what_better_does` with what kind of thing it is, and which piece."""
    def fact(kind, piece, text):
        return {"type": kind, "piece": piece, "text": text}

    played, better = _legal_san(fen, played_san), _legal_san(fen, better_san)
    if better is None:
        return None
    board = chess.Board(fen)
    me, b_type = board.turn, board.piece_type_at(better.from_square)
    name, lead = _PIECE[b_type], "The better move"
    after = board.copy(stack=False)
    after.push(better)
    if after.is_checkmate():
        return fact("mate", name, f"{lead} is checkmate.")
    if board.is_castling(better):
        return fact("castle", "king", f"{lead} is to castle. Your king gets safe.")  # allow-noncentral-caption: board fact
    if board.is_capture(better):
        taken = "pawn" if board.is_en_passant(better) else _PIECE[board.piece_type_at(better.to_square)]
        last = _last_move(line_san, fen)
        if played is not None and played.to_square == better.to_square:
            return fact("other_taker", taken, f"{lead} takes with your {name} instead.")  # allow-noncentral-caption: board fact
        if last and last[1] and last[0] == better.to_square:
            return fact("take_back", taken, f"{lead} takes back.")  # allow-noncentral-caption: board fact
        # Free is only free when they had not just taken something there, so
        # it needs the move before: without it, only "takes" is proved.
        if last and _safe_at(after, better.to_square):
            # A pawn behind is a pawn they are owed, not a gift.
            if _material(board, me) < _material(board, not me):
                return fact("win_back", taken, f"{lead} wins a {taken} back.")  # allow-noncentral-caption: board fact
            return fact("free", taken, f"{lead} takes a {taken} for free.")  # allow-noncentral-caption: board fact
        return fact("capture", taken, f"{lead} takes a {taken}.")  # allow-noncentral-caption: board fact
    before = _under_fire(board, me)
    if before and played is not None:
        after_played = board.copy(stack=False)
        after_played.push(played)
        left, fixed = _under_fire(after_played, me), _under_fire(after, me)
        saved = [sq for sq in before if sq in left and sq not in fixed
                 and sq not in (played.from_square, played.to_square)]
        if saved:
            piece = _PIECE[board.piece_type_at(max(saved, key=lambda q: (board.piece_type_at(q), -q)))]
            return fact("saved", piece, f"Your {piece} is under attack. {lead} fixes it.")  # allow-noncentral-caption: board fact
    hits = [q for q in _hits(after, better.to_square)
            if after.piece_type_at(q) != chess.PAWN]
    if hits and _safe_at(after, better.to_square):
        piece = _PIECE[max((after.piece_type_at(q) for q in hits), key=lambda t: _VALUE[t])]
        return fact("attack", piece, f"{lead} attacks a {piece}.")  # allow-noncentral-caption: board fact
    if better.from_square in _MINOR_HOME[me].get(b_type, ()):
        other = "other " if played is not None and board.piece_type_at(played.from_square) == b_type else ""
        return fact("develop", name, f"{lead} brings out your {other}{name}.")  # allow-noncentral-caption: board fact
    if b_type == chess.PAWN and better.to_square in _CENTRE:
        return fact("centre", "pawn", f"{lead} puts a pawn in the centre.")  # allow-noncentral-caption: board fact
    return fact("move", name, f"{lead} puts your {name} on {chess.square_name(better.to_square)}.")  # allow-noncentral-caption: engine fact


def _objective_text(obj: Mapping[str, Any], family_name: Optional[str],
                    idea: Optional[str], reveal: bool = True) -> Dict[str, str]:
    """Title and why, about the student's own move: what they did, what it
    allows, what the better move is for. Each part is said only when the
    stored engine line and the board prove it.

    `reveal=False` when the next step is to find the move: the words then
    stop before the answer."""
    if obj.get("moment"):
        from services.opening_moments import words
        return words(obj, reveal)
    fen, played, better = (str(obj.get(k) or "") for k in ("fen", "played_san", "better_san"))
    kind = obj.get("kind") or "early_decision"
    title = (teaching_point(fen, played, better) or {}).get("title")
    # The student's own mistake names the lesson; the book's words are second.
    if reveal:
        title = title or plain(idea)
    lead = {"unexpected_reply": "Your opponent leaves the usual moves here.",
            "after_book": "This is where you leave our line."}.get(kind)
    allowed = allowed_fact(fen, played, better, obj.get("reply_san"))
    allows = (allowed or {}).get("text")
    parts = [lead,
             what_you_did(fen, played, int(obj.get("played_games", obj.get("games")) or 0)),
             allows or "It cost you."]
    parts.append("Now find a better one." if not reveal
                 else "The better move stops that." if (allows or "").endswith("checkmate.")  # allow-noncentral-caption: board fact
                 else better_words(fen, played, better, obj.get("line_san"), allowed) or "There is a stronger move.")  # allow-noncentral-caption: engine fact
    return {"title": title or {"unexpected_reply": "When your opponent tries something else",
                               "after_book": "The moment you leave the usual moves"}.get(
                                   kind, "A better move in a familiar spot"),
            "why": " ".join(p for p in parts if p)}


def objective_idea(obj: Mapping[str, Any], lesson_key: Optional[str]) -> Optional[str]:
    """The lesson's own words for the stronger move, at this exact position."""
    if not lesson_key:
        return None
    from services.opening_library_service import OPENING_DATABASE
    canonical = (OPENING_DATABASE.get(lesson_key) or {}).get("canonical_key")
    return authored_idea_at(canonical, obj["fen"], obj["better_san"])


def practice_hint_for(obj: Mapping[str, Any]) -> str:
    """The idea to nudge with. Never the move itself."""
    point = teaching_point(obj["fen"], obj["played_san"], obj["better_san"]) or {}
    return point.get("title") or "Look at the whole board before you choose"


def objective_snapshot(obj: Mapping[str, Any]) -> Dict[str, Any]:
    """What the evidence store keeps about an objective (opening_learning)."""
    from services.opening_learning import snapshot
    fam = obj.get("family") or {}
    text = _objective_text(obj, fam.get("name"), objective_idea(obj, fam.get("lesson_key")))
    return snapshot(obj, title=text["title"])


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
REPLIES_READ = 3           # habits whose stored engine line is looked up
ENGINE_ROWS = 40           # plies of stored analysis read per game


def _pos(board_or_fen) -> str:
    fen = board_or_fen.fen() if isinstance(board_or_fen, chess.Board) else str(board_or_fen)
    return " ".join(fen.split()[:4])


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


async def _engine_rows(db, game_ids: List[str],
                       plies: int = ENGINE_ROWS) -> Dict[str, Dict[str, Dict[str, Any]]]:
    """game_id -> position -> stored evaluation row, for a handful of games.

    Read by id with only the first plies -- never a scan of game_analyses."""
    out: Dict[str, Dict[str, Dict[str, Any]]] = {}
    if not game_ids:
        return out
    cursor = db.game_analyses.find(
        {"game_id": {"$in": list(game_ids)}},
        {"_id": 0, "game_id": 1,
         "stockfish_analysis.move_evaluations": {"$slice": plies}})
    async for doc in cursor:
        rows = ((doc.get("stockfish_analysis") or {}).get("move_evaluations")) or []
        out[doc.get("game_id")] = {_pos(r.get("fen_before") or ""): r for r in rows
                                   if r.get("fen_before")}
    return out


def _reply_in(row: Mapping[str, Any]) -> Optional[str]:
    """The engine's answer to the move that was played, from its stored line."""
    line = row.get("pv_after_played") or []
    return str(line[0]) if isinstance(line, (list, tuple)) and line else None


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
    lesson_fams = _walk_order(families)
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
        # One entry per game: what this student answered, and what it cost.
        answers: Dict[str, List[Tuple[float, Dict[str, Any], Optional[str]]]] = defaultdict(list)
        best = Counter()
        for h in hits:
            row = (engine.get(h["game_id"]) or {}).get(_pos(fen))
            if not row or row.get("is_opponent_move"):
                continue
            mv = str(row.get("move") or "")
            b = str(row.get("best_move") or "")
            cp = row.get("cp_loss")
            if not isinstance(cp, (int, float)) or not b:
                continue
            # A student who left the line did so with one known move.
            answers[played or mv].append((min(float(cp), 1000.0), h, _reply_in(row)))
            best[b] += 1
        seen = sum(len(a) for a in answers.values())
        if seen < MIN_GAMES_FOR_AGAIN:
            continue
        better = best.most_common(1)[0][0]
        if played is None:
            # The usual answer; when none is, the one that cost the most.
            played = max(answers, key=lambda m: (len(answers[m]), sum(a[0] for a in answers[m])))
        mine = answers[played]
        # The cost of the move that is taught, and of no other. Averaged over
        # every answer, a good move took the blame for a bad one played in the
        # same spot: a student was told castling had cost them.
        avg = sum(a[0] for a in mine) / len(mine)
        if avg < cut or better == played or not _choice(fen, played, better):
            continue
        p_sq, b_sq = _move_squares(fen, played), _move_squares(fen, better)
        if not p_sq or not b_sq:
            continue
        replies = Counter(r for _cost, _hit, r in mine if r)
        first = mine[0][1]  # a game where this move was really played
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
            "games": seen,
            # The opponent's surprise repeats; the student's answer may not.
            "played_games": len(mine),
            "reply_san": replies.most_common(1)[0][0] if replies else None,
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
    found.sort(key=lambda o: -(o["avg_cost"] * o["played_games"]))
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


def _line_work(mastery: Optional[Mapping[str, Any]], colour: str) -> Tuple[int, int]:
    """(lesson views, practices) of the opening itself. Work on one decision
    from the student's own games is counted on the same row, and is not the
    opening's plans."""
    studied = studied_state(mastery, colour)
    views, practised = studied["lesson_views"], studied["assisted"] + studied["independent"]
    stored = (mastery or {}).get("objective_evidence")
    for ev in (stored.values() if isinstance(stored, Mapping) else ()):
        views -= int(ev.get("studied") or 0)
        if ev.get("player_color") == colour:
            practised -= int(ev.get("assisted") or 0) + int(ev.get("independent") or 0)
    return max(0, views), max(0, practised)


def _line_contains(lesson_key: Optional[str], fen: str, move_san: str) -> bool:
    """Does the lesson's main line itself play this move in this position?"""
    if not lesson_key:
        return False
    from services.opening_library_service import OPENING_DATABASE
    board = chess.Board()
    target, want = _pos(fen), _legal_san(fen, move_san)
    for step in (OPENING_DATABASE.get(lesson_key) or {}).get("main_line") or []:
        try:
            mv = board.parse_san(step["move"] if isinstance(step, dict) else str(step))
        except ValueError:
            return False
        if _pos(board) == target:
            return mv == want
        board.push(mv)
    return False


def _line_practice_evidence(obj: Mapping[str, Any],
                            mastery: Optional[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    """Practising the whole main line counts for this objective only when the
    line passes through this exact decision. Reciting a line says nothing
    about a decision that is not in it."""
    practice = (mastery or {}).get("last_practice_evidence") or {}
    when = _as_dt(practice.get("recorded_at"))
    if (not when or practice.get("player_color") != obj["player_color"]
            or practice.get("completion_kind") not in (None, "authored_line")):
        return None
    fam = obj.get("family") or {}
    if not _line_contains(fam.get("lesson_key"), obj["fen"], obj["better_san"]):
        return None
    from services.opening_learning import snapshot
    event = "independent" if str(practice.get("status")) == "independent_practice" else "assisted"
    return {**snapshot(obj), "first_at": when, "last_at": when, f"last_{event}": when,
            event: 1, "virtual": True}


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


async def _gather(db, user_id: str, with_moments: bool = True) -> Dict[str, Any]:
    """Everything the page and the lesson read, from one pass over the stores."""
    from services.opening_library_service import resolve_teachable_opening
    from services.standard_chess import without_variants

    games = await db.games.find(
        # Games against the coach are practice, often from a set position;
        # the repertoire is what the student plays in real games.
        {"user_id": user_id, "platform": {"$ne": "coach"}},
        {"_id": 0, "game_id": 1, "opening": 1, "user_color": 1,
         "date_played_iso": 1, "played_at_utc": 1, "imported_at": 1,
         "user_rating": 1, "white_rating": 1, "black_rating": 1,
         "white_elo": 1, "black_elo": 1, "platform": 1, "is_analyzed": 1},
    ).sort("played_at_utc", -1).limit(GAMES_READ).to_list(GAMES_READ)
    games = without_variants(games)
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
        extra = without_variants(extra)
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

    # The choice made most often comes first. The stores' own order ranks a
    # habit over all its positions; only the shown position is claimed here.
    objectives.sort(key=lambda o: -int(o["games"]))

    # The board plays the student's own game into the teaching position.
    wanted = {o["example_game_id"] for o in objectives
              if o.get("example_game_id") and not o.get("line_san")}
    pgns = {}
    if wanted:
        async for g in db.games.find({"user_id": user_id, "game_id": {"$in": list(wanted)}},
                                     {"_id": 0, "game_id": 1, "pgn": 1}):
            pgns[g["game_id"]] = g.get("pgn")
    for o in objectives:
        if not o.get("line_san"):
            o["line_san"] = line_to_position(pgns.get(o.get("example_game_id")), o["fen"])
    # The engine's reply to the student's move, for the habits that did not
    # come with one: a few games by id, first plies only.
    bare = [o for o in objectives if not o.get("reply_san") and o.get("example_game_id")][:REPLIES_READ]
    if bare:
        try:
            rows = await _engine_rows(db, sorted({o["example_game_id"] for o in bare}))
        except Exception:
            rows = {}  # the words fall back to what is proved without it
        for o in bare:
            row = (rows.get(o["example_game_id"]) or {}).get(_pos(o["fen"])) or {}
            if str(row.get("move") or "") == o["played_san"]:
                o["reply_san"] = _reply_in(row)
    # A decision the student only meets by first playing a move we teach them
    # out of is not a lesson of its own: teaching it endorses that move.
    for o in objectives:
        o["follows"] = next(
            (u["key"] for u in objectives
             if u is not o and u["player_color"] == o["player_color"] and u["line_san"]
             and o["line_san"][:len(u["line_san"]) + 1] == u["line_san"] + [u["played_san"]]),
            None)

    # What the student has done about each objective, and what new games say.
    from services import opening_learning as learn
    evidence = learn.evidence_by_objective(mastery_rows)
    for o in objectives:
        if o["key"] not in evidence:
            fam = o.get("family") or {}
            line = _line_practice_evidence(o, mastery_by_key.get(fam.get("lesson_key") or ""))
            if line:
                evidence[o["key"]] = line
    checks = await learn.new_game_checks(db, user_id, evidence, games, game_date)
    # The coach file's own measured repeats count too; a game it read may be
    # outside the window above.
    for o in objectives:
        if o["key"] not in evidence:
            continue
        have = {h["game_id"] for h in checks.get(o["key"]) or []}
        first = _as_dt(evidence[o["key"]].get("first_at"))
        for inst in o["instances"]:
            when = game_date.get(inst.get("game_id"))
            if inst.get("game_id") in have or not when or not first or when <= first:
                continue
            checks.setdefault(o["key"], []).append(
                {"game_id": inst.get("game_id"), "when": when, "fen": inst.get("fen"),
                 "move_number": inst.get("move_number"), "event": "same_decision_again"})
        checks.get(o["key"], []).sort(key=lambda h: h["when"])
    learning = learn.build_learning(evidence, checks)
    # No early choice left to work on: one real moment from their own games,
    # said as one moment, before any general lesson.
    moments: List[Dict[str, Any]] = []
    if with_moments and not _queue(objectives, learning):
        from services.opening_moments import opening_moments
        try:
            moments = await opening_moments(db, user_id, games, families, game_family, game_date,
                                            rating, taken={_pos(o["fen"]) for o in objectives})
        except Exception:  # an extra, never the reason the page is down
            logger.exception("[OPENING_COACH] moments failed")
        # A spot only reached through a move we teach them out of is not new.
        moments = [m for m in moments if not any(
            u["player_color"] == m["player_color"] and u.get("line_san")
            and m["line_san"][:len(u["line_san"]) + 1] == u["line_san"] + [u["played_san"]]
            for u in objectives)]
    return {"learning": learning, "moments": moments,
            "games": games, "grouped": grouped, "families": families, "game_family": game_family,
            "game_date": game_date, "mastery_rows": mastery_rows, "mastery_by_key": mastery_by_key,
            "objectives": objectives, "habits_by_family": habits_by_family, "rating": rating}


async def build_opening_coach(db, user_id: str, with_moments: bool = True) -> Dict[str, Any]:
    from services.opening_learning import public_learning
    from services.opening_library_service import OPENING_DATABASE

    ctx = await _gather(db, user_id, with_moments)
    games, grouped, families = ctx["games"], ctx["grouped"], ctx["families"]
    game_family, game_date = ctx["game_family"], ctx["game_date"]
    mastery_rows, mastery_by_key = ctx["mastery_rows"], ctx["mastery_by_key"]
    objectives, habits_by_family = ctx["objectives"], ctx["habits_by_family"]

    learning = ctx["learning"]
    recommendation, chosen_key = _recommend(objectives, families, mastery_by_key,
                                            game_date, learning, _analysed(games),
                                            ctx["moments"])

    repertoire = {"white": [], "black": []}
    for (colour, _), fam in sorted(families.items(), key=lambda kv: -len(kv[1]["game_ids"])):
        n = len(fam["game_ids"])
        studied = studied_state(mastery_by_key.get(fam["lesson_key"] or ""), colour)
        if habits_by_family.get((colour, fam["family_key"])):
            early = "one_repeated_problem" if habits_by_family[(colour, fam["family_key"])] == 1 else "repeated_problems"
        elif n >= MIN_GAMES_FOR_A_READ and _analysed(games):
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
            # "you" | "opponent" | None: whose choice the opening is.
            "chosen_by": chosen_by(fam),
            "early_decisions": early,
            "studied": {k: studied[k] for k in ("lesson_views", "assisted", "independent")},
            "preview_fen": _lesson_preview_fen(fam["lesson_key"]),
            "preview_line_san": _lesson_preview_line(fam["lesson_key"]),
            "lesson_key": fam["lesson_key"],
            "last_played": fam["last_played"] or None,
        })

    return {
        "schema": SCHEMA,
        "assessment": (await _no_games(db, user_id) if not games else
                       _assessment(games, families, objectives, recommendation, learning)),
        "recommendation": recommendation,
        "continue": _continue(mastery_rows, chosen_key, OPENING_DATABASE),
        "recent_developments": _recent(games, families, game_family, learning, game_date),
        "learning": public_learning(learning),
        "repertoire": repertoire,
        "library": {"count": len(OPENING_DATABASE), "href": "/openings?view=library"},
        "unsupported": [
            "The coach reads your games. It does not read your own words yet.",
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


_CTA = {"still_recurring": "Practise it again", "in_progress": "Try it again",
        "practised_assisted": "Try it without help", "studied": "Practise it"}
# Put to rest until a new game says otherwise.
_DONE = ("practised_independently", "applied_in_game")


def _queue(objectives, learning) -> List[Tuple[Dict[str, Any], str]]:
    """The objectives still worth a session, in the order to offer them."""
    from services.opening_learning import is_stuck
    ranked = []
    for i, obj in enumerate(objectives):
        entry = learning.get(obj["key"]) or {}
        status = entry.get("status") or "new"
        if status in _DONE or obj.get("follows"):
            continue
        if status == "still_recurring":
            rank = 0          # it came back in a real game: that is the news
        elif not (obj.get("family") or {}).get("lesson_key"):
            rank = 3          # there is no lesson to send them to
        elif is_stuck(entry.get("evidence"), status):
            rank = 2          # tried several times; let something else in first
        else:
            rank = 1
        ranked.append((rank, i, obj, status))
    ranked.sort(key=lambda r: r[:2])
    return [(obj, status) for _, _, obj, status in ranked]


def _because(learning, chosen_key: Optional[str]) -> Optional[str]:
    """Why the recommendation is not the one they just worked on."""
    done = [e for k, e in learning.items() if e["status"] in _DONE and k != chosen_key]
    if not done:
        return None
    last = max(done, key=lambda e: max([_as_dt(e["evidence"].get("last_at")) or
                                        _as_dt(e["evidence"]["first_at"])]
                                       + [h["when"] for h in e["checks"]]))
    if last["status"] == "applied_in_game":
        return "You used your last lesson in a real game. Here is the next one."
    return "You found the last move on your own. Here is the next one."


def _practice_links(fen, move, colour, href) -> Dict[str, Any]:
    from services.opening_practice_play import play_link
    return {"play_with_coach": play_link(fen, colour, href),
            "watch_with_coach": watch_link(fen, move, colour, href)}


def _moment_headline(obj, finding: bool) -> str:
    from services.opening_moments import headline
    # While they are looking for the move, the headline keeps it to itself.
    return "One move is worth a second try." if finding else headline(obj)


def _moment_queue(moments, learning, mastery_by_key) -> List[Tuple[Dict[str, Any], str]]:
    """The moments still worth a session, the one already begun first."""
    from services.opening_learning import is_stuck
    out = []
    for i, obj in enumerate(moments or ()):
        entry = learning.get(obj["key"]) or {}
        status = entry.get("status") or "new"
        if status in _DONE or is_stuck(entry.get("evidence"), status):
            continue
        if obj["kind"] == "handled_well":
            # It leads into the lesson; once they have been there it is said.
            lesson = (obj.get("family") or {}).get("lesson_key")
            if lesson and any(_line_work(mastery_by_key.get(lesson), obj["player_color"])):
                continue
        out.append((status == "new", i, obj, status))
    out.sort(key=lambda r: r[:2])
    return [(obj, status) for _, _, obj, status in out]


def _session(obj, status: str, game_date, learning) -> Tuple[Dict[str, Any], Optional[str]]:
    """The recommendation for one decision from the student's own games."""
    from urllib.parse import quote

    from services.opening_learning import STATUS_TEXT
    fam = obj.get("family")
    lesson_key = (fam or {}).get("lesson_key")
    colour = obj["player_color"]
    # Past the lesson, the student is asked to find the move. Drawing the
    # answer on the way to the board would make "on your own" untrue.
    kind = obj.get("kind") or "early_decision"
    finding = bool(lesson_key) and status in _CTA and kind != "handled_well"
    text = _objective_text(obj, (fam or {}).get("name"), objective_idea(obj, lesson_key),
                           reveal=not finding)
    arrows = []
    if obj.get("played"):
        arrows.append({"from": obj["played"][0], "to": obj["played"][1], "kind": "played"})
    if not finding:
        arrows.append({"from": obj["better"][0], "to": obj["better"][1], "kind": "better"})
    if lesson_key and kind == "handled_well":
        href, label = f"/openings/{lesson_key}?player_color={colour}", "See what comes next"
    elif lesson_key:
        href = f"/openings/{lesson_key}?player_color={colour}&objective={quote(obj['key'], safe='')}"
        # Having been through the lesson, the next step is the move itself.
        if finding:
            href += "&practice=1"
        label = _CTA.get(status, "Start the session")
    else:
        href, label = obj.get("review_url"), "See it in your game"
    return {
        "objective": {"key": obj["key"], "title": text["title"], "why": text["why"],
                      "kind": kind,
                      **({"headline": _moment_headline(obj, finding)} if obj.get("moment") else {})},
        "opening": ({"lesson_key": lesson_key, "name": fam["name"],
                     "player_color": colour, "family_key": fam["family_key"]}
                    if fam else None),
        "board": {"fen": obj["fen"], "orientation": colour,
                  "line_san": obj.get("line_san") or [],
                  "better_line_san": [] if finding else [obj["better_san"]],
                  "answer_hidden": finding,
                  "arrows": arrows},
        "evidence": _evidence(obj, game_date),
        "status": status,
        "status_text": STATUS_TEXT.get(status),
        "because": _because(learning, obj["key"]),
        "cta": {"label": label, "href": href},
        "practice": _practice_links(obj["fen"], obj["better_san"], colour, href),
    }, lesson_key


def _recommend(objectives, families, mastery_by_key, game_date,
               learning, analysed: bool = True,
               moments=()) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """One session: the first decision not yet put to rest, else one moment
    from their own games, else the plans of an opening they play, else a real
    game."""
    for obj, status in (_queue(objectives, learning)
                        or _moment_queue(moments, learning, mastery_by_key))[:1]:
        return _session(obj, status, game_date, learning)

    # No early decision left to work on: the plans of an opening they really
    # play, most played first, never a random one from the library -- and
    # never one whose lesson they have already practised.
    mains = sorted((f for f in families.values()
                    if f["lesson_key"] and len(f["game_ids"]) >= MIN_GAMES_FOR_A_READ),
                   key=lambda f: -len(f["game_ids"]))
    for fam in mains:
        key = f"opening:{fam['player_color']}:{fam['family_key']}:plans"
        views, practised = _line_work(mastery_by_key.get(fam["lesson_key"]), fam["player_color"])
        if practised or views >= PLAN_VIEWS:
            continue
        seen = bool(views)
        side = fam["player_color"].title()
        href = f"/openings/{fam['lesson_key']}?player_color={fam['player_color']}"
        if seen:
            href += "&practice=1"
        # "No early move keeps costing you" is only true when none was found.
        found = not analysed or any((o.get("family") or {}).get("family_key") == fam["family_key"]
                    and o["player_color"] == fam["player_color"] for o in objectives)
        return {
            "objective": {"key": key,
                          "title": f"What to aim for in the {_name(fam['name'])}",
                          "why": (f"You {_verb(fam)} the {_name(fam['name'])} as {side} a lot. "
                                  + ("" if found else "No early move keeps costing you there. ")
                                  + "Next is knowing what to aim for after the first moves."),
                          "kind": "plans"},
            "opening": {"lesson_key": fam["lesson_key"], "name": fam["name"],
                        "player_color": fam["player_color"], "family_key": fam["family_key"]},
            "board": {"fen": _lesson_preview_fen(fam["lesson_key"]), "orientation": fam["player_color"],
                      "line_san": _lesson_preview_line(fam["lesson_key"]),
                      "better_line_san": [], "arrows": []},
            "evidence": [],
            "status": "studied" if seen else "new",
            "status_text": STATUS_TEXT_PLANS if seen else None,
            "because": _because(learning, key),
            "cta": {"label": "Practise it" if seen else "Start the session", "href": href},
            "practice": _practice_links(_lesson_preview_fen(fam["lesson_key"]), None,
                                        fam["player_color"], href),
        }, fam["lesson_key"]
    if not mains:
        return None, None
    # Every lesson they need has been worked through. Saying so and sending
    # them to play is honest; offering the same introduction again is not.
    fam = mains[0]
    fen = _lesson_preview_fen(fam["lesson_key"])
    return {
        "objective": {"key": f"opening:{fam['player_color']}:{fam['family_key']}:play",
                      "title": f"Now play the {_name(fam['name'])}",
                      "why": ("You have worked through the lessons for your openings. "
                              "Next is using them in a real game. "
                              "I read your new games and start from what I see."),
                      "kind": "play"},
        "opening": {"lesson_key": fam["lesson_key"], "name": fam["name"],
                    "player_color": fam["player_color"], "family_key": fam["family_key"]},
        "board": {"fen": fen, "orientation": fam["player_color"],
                  "line_san": _lesson_preview_line(fam["lesson_key"]),
                  "better_line_san": [], "arrows": []},
        "evidence": [],
        "status": "new",
        "status_text": None,
        "because": _because(learning, None),
        "cta": {"label": "Play a game", "href": "/play-with-coach"},
        "practice": _practice_links(fen, None, fam["player_color"], "/openings"),
    }, fam["lesson_key"]


# A lesson read this often without practising is not offered a further time.
PLAN_VIEWS = 2
STATUS_TEXT_PLANS = "You went through this lesson. Next, play the moves yourself."


def _evidence(obj, game_date) -> List[Dict[str, Any]]:
    out = []
    for inst in obj["instances"]:
        gid = inst.get("game_id")
        d = game_date.get(gid)
        out.append({"game_id": gid, "date": d.date().isoformat() if d else None,
                    "move_number": inst.get("move_number"), "fen": inst.get("fen"),
                    "href": f"/game/{gid}?move={inst.get('move_number')}"})
    out.sort(key=lambda e: e["date"] or "", reverse=True)
    # One game is enough to say "in one game", and only for that.
    return out if obj.get("moment") or len(out) >= MIN_GAMES_FOR_AGAIN else []


async def _no_games(db, user_id: str) -> Dict[str, Any]:
    """There is nothing to read. Why differs, and so does what to do next:
    13 of 86 accounts were told to connect their games on 2026-12-09, and 10
    of those had games -- all of them against the coach, which this page
    leaves out on purpose."""
    out = {"body": [], "games_read": 0, "uncertainty": None}
    if await db.games.find_one({"user_id": user_id, "platform": "coach"}, {"_id": 0, "game_id": 1}):
        return {**out, "state": "coach_games_only",
                "headline": "So far I have only seen our games together.",
                "body": ["Here I read your games against other people.",
                         "Bring those in and I will read your openings."]}
    user = {}
    if getattr(db, "users", None) is not None:
        user = await db.users.find_one(
            {"user_id": user_id},
            {"_id": 0, "chess_com_username": 1, "chesscom_username": 1, "lichess_username": 1}) or {}
    if any(user.get(k) for k in ("chess_com_username", "chesscom_username", "lichess_username")):
        return {**out, "state": "linked_no_games",
                "headline": "Your account is linked, but no games are here yet.",
                "body": ["Once they arrive, I will read your openings."]}
    return {**out, "state": "no_games",
            "headline": "Connect your games and I will read your openings.",
            "uncertainty": "There are no games to read yet."}


def _analysed(games) -> bool:
    """Has the engine been through any of these games? Without that, "no move
    keeps costing you" is not a finding, it is silence."""
    return any(g.get("is_analyzed") for g in games)


def _walk_order(families) -> List[Dict[str, Any]]:
    """The lesson families whose games are walked for repeated mistakes."""
    return sorted((f for f in families.values() if f.get("lesson_key")),
                  key=lambda f: -len(f["game_ids"]))[:WALK_FAMILIES]


def _why_this_one(rec, families, objectives, learning, analysed: bool) -> Optional[str]:
    """Why this opening and not the one they meet most."""
    opening = rec.get("opening") or {}
    fam = families.get((opening.get("player_color"), opening.get("family_key")))
    if rec.get("status") == "still_recurring":
        return "It came back in a new game, so it comes first."
    if fam is None:
        return None
    top = max(families.values(), key=lambda f: len(f["game_ids"]))
    if top is fam or len(top["game_ids"]) <= len(fam["game_ids"]):
        return None if len(families) < 2 else f"You {_verb(fam)} it more than any other."
    more = f"You {_verb(top)} the {_name(top['name'])} more."
    theirs = [o for o in objectives if (o.get("family") or {}).get("family_key") == top["family_key"]
              and o["player_color"] == top["player_color"]]
    if not top.get("lesson_key"):
        return f"{more} I have no lesson for that one yet."
    if theirs:
        mine = next((o for o in objectives if o["key"] == rec["objective"]["key"]), None)
        if all((learning.get(o["key"]) or {}).get("status") in _DONE for o in theirs):
            return f"{more} You already worked on your move there."
        if mine and int(mine["games"]) > max(int(o["games"]) for o in theirs):
            return f"{more} But this mistake comes up more often."
        return f"{more} That one has a move to fix too."
    if rec["objective"]["kind"] in ("plans", "play"):
        return f"{more} You already went through that lesson."
    if analysed and top in _walk_order(families):
        return f"{more} I found no early move that keeps costing you there."
    return None


def _assessment(games, families, objectives, rec, learning) -> Dict[str, Any]:
    """One headline, then today's session and why it was picked. The session
    carries its own reason, so the mistake itself is not told twice."""
    n, analysed = len(games), _analysed(games)
    chosen = (rec or {}).get("objective") or {}
    opening = (rec or {}).get("opening") or {}
    kind = chosen.get("kind")
    where = (f"the {_name(opening.get('name'))} as {str(opening.get('player_color')).title()}"
             if opening else "")
    body: List[str] = []
    if kind in ("early_decision", "after_book", "unexpected_reply"):
        head = {
            "early_decision": "One early choice keeps costing you.",
            "after_book": "One move after our line keeps costing you.",
            "unexpected_reply": "One surprise from your opponents keeps costing you.",
        }[kind]
        if where:
            body.append(f"Today we work on {where}.")
    elif chosen.get("headline"):
        head = chosen["headline"]
        body.append("You have worked on your early moves." if objectives
                    else "No early move keeps costing you.")
        if where:
            body.append(f"So today is one moment from {where}.")
    else:
        if objectives:
            # Worked on is not fixed: only new games can say that.
            head = "You have worked on your early moves."
        elif not families:
            head = "I could not name the openings in your games yet."
        elif not analysed:
            head = "I have not been through your moves yet."
        else:
            head = "No early move keeps costing you so far."
        if kind == "plans":
            body.append(f"Today is about the plans in {where}.")
        elif kind == "play":
            body.append("Today is for using what you learned in a real game.")
        if objectives:
            body.append("Your new games will show if it helped.")
        elif not analysed:
            body.append("I read your openings first, then every move.")
        elif not rec:
            body.append("This can change as you play more games.")
    if rec and kind != "play" and (not chosen.get("headline") or rec.get("status") == "still_recurring"):
        body.append(_why_this_one(rec, families, objectives, learning, analysed))
    return {"headline": head, "body": [b for b in body if b], "games_read": n, "state": "ready",
            "uncertainty": ("You have only a few games so far. This is a first look."
                            if n < 20 else None)}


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


_GAME_TEXT = {
    "same_decision_again": "The spot from your lesson came up again. You made the same move.",
    "chose_better": "The spot from your lesson came up again. You chose a good move.",
}


def _recent(games, families, game_family, learning, game_date) -> List[Dict[str, Any]]:
    """What the newest games changed, from stored facts only."""
    out: List[Dict[str, Any]] = []
    # The spot from a lesson, met again in a real game: told either way.
    for key, entry in learning.items():
        ev = entry["evidence"]
        for hit in entry["checks"]:
            text = _GAME_TEXT.get(hit["event"])
            if not text:
                continue
            fam = game_family.get(hit["game_id"])
            out.append({"game_id": hit["game_id"], "date": hit["when"].date().isoformat(),
                        "family_key": fam[1] if fam else None,
                        "player_color": ev.get("player_color"), "objective_key": key,
                        "event": hit["event"], "move_number": hit["move_number"],
                        "fen": hit["fen"], "line_san": [], "text": text})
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
      learning       the history per objective, studied / with help / alone /
                     used in games / still happening (opening_learning)

    Home or Progress wanting only the history should call
    opening_learning.opening_learning, which reads far less.
    """
    from services.opening_learning import last_activity
    # Home's bar is a choice that repeats, so it does not look for one moment.
    page = await build_opening_coach(db, user_id, with_moments=False)
    rec = page.get("recommendation") or {}
    candidate = None
    if (rec.get("objective") or {}).get("kind") in ("early_decision", "after_book", "unexpected_reply"):
        candidate = {
            "topic_key": rec["objective"]["key"],
            "what_to_do": rec["objective"]["title"],
            "why": rec["objective"]["why"],
            "status": rec.get("status"),
            "because": rec.get("because"),
            "games": len(rec.get("evidence") or []),
            "href": (rec.get("cta") or {}).get("href"),
        }
    rows = await db.user_opening_mastery.find({"user_id": user_id}, {"_id": 0}).to_list(200)
    return {"candidate": candidate, "last_activity": last_activity(rows),
            "learning": page["learning"]}


async def objective_by_key(db, user_id: str, key: str) -> Optional[Dict[str, Any]]:
    """The student's own objective, rebuilt from the coach file, for the lesson.

    Returns None unless the key names a habit that still passes
    habit_objective -- a stale or forged key never reaches the board.
    """
    if not key or not str(key).startswith("opening:"):
        return None
    ctx = await _gather(db, user_id)
    for obj in ctx["objectives"] + ctx["moments"]:
        if obj["key"] != key:
            continue
        if not obj.get("line_san"):
            g = await db.games.find_one({"user_id": user_id, "game_id": obj["example_game_id"]},
                                        {"_id": 0, "pgn": 1})
            obj["line_san"] = line_to_position((g or {}).get("pgn"), obj["fen"])
        return obj
    return None
