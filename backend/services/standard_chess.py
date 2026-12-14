"""Is this game standard chess? One answer, for everything that coaches.

The coach reads every game as ordinary chess. A variant is not: the aim of the
game is different, so a "mistake" found in one teaches the student something
false. 2026-12-09: a student was given a Racing Kings position as a piece
safety puzzle, and 41 variant games were stored for 16 players.

A variant is kept out at the import (journey_service, routes/analysis), again
at the analysis worker, and again where puzzles, coach files and habits are
built, so an old stored game cannot get through either.

What counts as standard:
  * no Variant header, "Standard" or "Chess";
  * "From Position", and odds games, where the rules are those of chess and
    only the start differs. A student sparring from a set position is playing
    chess and is coached on it.
Chess960 is a variant here: castling and every opening idea differ.
"""
from __future__ import annotations

import re
from typing import Any, Iterable, List, Mapping, Optional

_STANDARD = {"", "-", "?", "standard", "chess", "normal", "from position", "fromposition"}
_HEADER = re.compile(r'^\s*\[\s*(\w+)\s+"(.*)"\s*\]\s*$')
_HOME_RANK = "rnbqkbnr"


# Until 2026-12-09 the import wrote a variant's name in front of its opening:
# "Racing Kings - None", "Chess960 - English Opening". All 41 stored variant
# games carry it, so a read without the PGN can still tell.
_OPENING_LABEL = re.compile(
    r"^\s*(chess\s?960|fischer ?random|racing kings|atomic|crazyhouse|antichess|three-check|king of the hill"
    r"|horde|bughouse) - ", re.I)


def is_standard_name(name: Any) -> bool:
    """True for the names the platforms give to standard chess."""
    return str(name or "").strip().lower() in _STANDARD


def pgn_headers(pgn: Any) -> dict:
    """The header block, names lowercased.

    Read by hand rather than by python-chess: games imported through
    parse_pgn_games were stored with [Fen] and [Setup], which python-chess
    does not recognise."""
    out: dict = {}
    for line in str(pgn or "").splitlines():
        if not line.strip():
            if out:
                break
            continue
        found = _HEADER.match(line)
        if not found:
            break
        out.setdefault(found.group(1).lower(), found.group(2))
    return out


def _is_shuffled_start(fen: Any) -> bool:
    """A Chess960 start: a full home rank of the usual pieces, in another order."""
    parts = str(fen or "").split()
    ranks = parts[0].split("/") if parts else []
    if len(ranks) != 8:
        return False
    for rank in (ranks[0], ranks[7]):
        low = rank.lower()
        if low != _HOME_RANK and sorted(low) == sorted(_HOME_RANK):
            return True
    return False


def variant_in_pgn(pgn: Any) -> Optional[str]:
    """The variant's name, or None when the game is standard chess."""
    headers = pgn_headers(pgn)
    name = headers.get("variant", "")
    if not is_standard_name(name):
        return name.strip()
    if _is_shuffled_start(headers.get("fen")):
        return "Chess960"
    return None


def variant_in_platform_game(game: Mapping[str, Any], platform: str) -> Optional[str]:
    """The same question of a game as Chess.com or Lichess sends it."""
    name = game.get("rules") if platform == "chess.com" else game.get("variant")
    if isinstance(name, Mapping):
        name = name.get("key") or name.get("name")
    if not is_standard_name(name):
        return str(name)
    if _is_shuffled_start(game.get("initialFen") or game.get("initial_setup")):
        return "Chess960"
    return variant_in_pgn(game.get("pgn"))


def is_variant_game(game: Mapping[str, Any]) -> bool:
    """A stored game. The caller must have read its `pgn` or its `opening`."""
    opening = game.get("opening")
    if isinstance(opening, str) and _OPENING_LABEL.match(opening):
        return True
    return variant_in_pgn(game.get("pgn")) is not None


def without_variants(games: Iterable[Mapping[str, Any]]) -> List[Any]:
    """Only the standard games, in the order given."""
    return [game for game in games if not is_variant_game(game)]


async def variant_ids(db, game_ids: Iterable[Any]) -> set:
    """Which of these stored games are variants, by `is_variant_game`.

    For anything that already holds a game id -- a stored plan, a stored day,
    a stored last game -- and was made before (or without) the check: it reads
    the game again rather than trusting what was stored (tester, 14 Dec: Home
    3's FIX card opened a Racing Kings game, coached as chess). A game that
    cannot be read is not called a variant: there is nothing to judge."""
    ids = sorted({str(g) for g in game_ids if g})
    if not ids:
        return set()
    rows = await db.games.find({"game_id": {"$in": ids}},
                               {"_id": 0, "game_id": 1, "pgn": 1, "opening": 1}).to_list(None)
    return {str(r.get("game_id")) for r in rows if is_variant_game(r)}


__all__ = ["is_standard_name", "is_variant_game", "pgn_headers", "variant_in_pgn",
           "variant_in_platform_game", "variant_ids", "without_variants"]
