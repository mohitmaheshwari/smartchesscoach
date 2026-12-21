"""
Automatic Game Sync & Analysis Service

Handles:
1. Background polling for new games from Chess.com/Lichess
2. Smart game selection (prefer rapid/classical, skip bullet)
3. Silent auto-analysis (max 3 games/user/day, 15 on first join)
4. Journey Dashboard data generation
5. Notifications when new analysis is ready
6. Initial player report on first sync
"""

import asyncio
import json
import logging
import re
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, List, Optional, Tuple
import httpx
from pymongo.errors import DuplicateKeyError

from services.standard_chess import is_standard_name, variant_in_pgn, variant_in_platform_game
from services.first_game import FIRST_GAME_PRIORITY, express_hold
from services.live_play_guard import just_finished_game

# Import centralized config
from config import (
    LLM_PROVIDER, LLM_MODEL,
    FIRST_SYNC_MAX_GAMES, DAILY_SYNC_MAX_GAMES, 
    SYNC_INTERVAL_HOURS, MIN_GAME_MOVES, FIRST_SYNC_MONTHS
)

logger = logging.getLogger(__name__)

# The worker's "finished within the last few hours somewhere else" priority.
# The worker sorts priority DESC, so this outranks routine syncs (5..9) and
# bulk re-analysis (0 / missing), and stays below a first sync (20..30).
#
# A game the student finished on OUR board does NOT stop here: it goes in at
# FIRST_GAME_PRIORITY (see the queue block below). This number is for a game
# that finished recently anywhere else -- on lichess.org, in their app, on
# chess.com -- where nobody is sitting on a page waiting for it.
LIVE_GAME_PRIORITY = 10

# How recently a synced game must have STARTED to count as live. Measured
# 2026-11-09 over 22,164 auto-synced games: 18,267 were imported within 30
# minutes of their start and 19,567 within 3 hours; the rest are backlog
# (2,291 more than a day late). Three hours also covers a long classical game,
# whose start is well before its end.
FRESH_GAME_WINDOW = timedelta(hours=3)


def is_fresh_game(played_at: Any, now: Optional[datetime] = None) -> bool:
    """True when a game started within FRESH_GAME_WINDOW of now.

    A missing or non-datetime value is not fresh, so a game with no typed
    start time keeps the routine priority instead of jumping the queue.
    """
    if not isinstance(played_at, datetime):
        return False
    if played_at.tzinfo is None:
        played_at = played_at.replace(tzinfo=timezone.utc)
    now = now or datetime.now(timezone.utc)
    return timedelta(0) <= now - played_at <= FRESH_GAME_WINDOW

# Configuration (from config.py)
MAX_GAMES_PER_DAY = DAILY_SYNC_MAX_GAMES
INITIAL_GAMES_TO_ANALYZE = FIRST_SYNC_MAX_GAMES
INITIAL_IMPORT_MONTHS = FIRST_SYNC_MONTHS
PREFERRED_TIME_CONTROLS = ["rapid", "classical", "correspondence"]
SKIP_TIME_CONTROLS = ["bullet", "ultrabullet"]


def extract_opening_from_pgn(pgn: str) -> Dict[str, str]:
    """
    Extract opening information from PGN headers.
    
    Returns dict with:
    - eco: ECO code (e.g., "B00")
    - opening: Opening name
    - opening_url: URL to opening info (if available)
    """
    result = {
        "eco": None,
        "opening": None,
        "opening_name": None,
        "opening_url": None
    }
    
    if not pgn:
        return result
    
    # Extract ECO code
    eco_match = re.search(r'\[ECO\s+"([^"]+)"\]', pgn)
    if eco_match:
        result["eco"] = eco_match.group(1)
    
    # Extract Opening name - try multiple header names
    # Chess.com uses ECOUrl which contains the opening name
    eco_url_match = re.search(r'\[ECOUrl\s+"([^"]+)"\]', pgn)
    if eco_url_match:
        result["opening_url"] = eco_url_match.group(1)
        # Parse opening name from URL: https://www.chess.com/openings/Nimzowitsch-Defense-Declined-Williams-Variation
        url = eco_url_match.group(1)
        if "/openings/" in url:
            opening_slug = url.split("/openings/")[-1]
            # Convert slug to readable name
            result["opening_name"] = opening_slug.replace("-", " ")
            result["opening"] = result["opening_name"]
    
    # Try standard Opening header
    opening_match = re.search(r'\[Opening\s+"([^"]+)"\]', pgn)
    if opening_match and not result["opening"]:
        result["opening"] = opening_match.group(1)
        result["opening_name"] = opening_match.group(1)
    
    # Lichess uses "Opening" header directly
    # Also check for Variant header on Lichess
    variant_match = re.search(r'\[Variant\s+"([^"]+)"\]', pgn)
    if variant_match:
        variant = variant_match.group(1)
        # "Racing Kings - None" used to be written here as the opening, and the
        # openings pages then listed it as one of the student's openings.
        if not is_standard_name(variant):
            result["opening"] = None
            result["opening_name"] = None
    
    return result


async def backfill_opening_info(db, user_id: str = None) -> int:
    """
    Backfill opening info for existing games that don't have it.
    
    Args:
        db: Database connection
        user_id: Optional - if provided, only backfill for this user
    
    Returns:
        Number of games updated
    """
    query = {"opening": {"$in": [None, ""]}}
    if user_id:
        query["user_id"] = user_id
    
    games = await db.games.find(query, {"_id": 1, "game_id": 1, "pgn": 1}).to_list(1000)
    
    updated = 0
    for game in games:
        pgn = game.get("pgn", "")
        if not pgn:
            continue
        
        opening_info = extract_opening_from_pgn(pgn)
        
        if opening_info.get("opening"):
            await db.games.update_one(
                {"_id": game["_id"]},
                {"$set": {
                    "eco": opening_info.get("eco"),
                    "opening": opening_info.get("opening"),
                    "opening_name": opening_info.get("opening_name"),
                    "opening_url": opening_info.get("opening_url")
                }}
            )
            updated += 1
            logger.info(f"Backfilled opening for game {game.get('game_id')}: {opening_info.get('opening')}")
    
    logger.info(f"Backfilled opening info for {updated} games")
    return updated


def chesscom_archive_months(since_timestamp: Optional[int], now: datetime) -> List[tuple]:
    """
    Every (year, month) archive a sync has to read, oldest first.

    Chess.com serves one archive per calendar month. Reading only the current
    month loses every game played before the 1st that we had not yet imported:
    on the 1st the new archive is near-empty, the watermark advances to
    whatever is in it, and late-month games sit behind it permanently.

    Built walking BACK from the current month so the current month is ALWAYS
    the last entry — a watermark that has gone stale must not strand the sync
    in old archives, which is what walking forward from it did. Depth is
    bounded by FIRST_SYNC_MONTHS, which also bounds the request count.
    """
    since_month = None
    if since_timestamp:
        since_dt = datetime.fromtimestamp(since_timestamp, timezone.utc)
        since_month = (since_dt.year, since_dt.month)

    months: List[tuple] = []
    cursor = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    for _ in range(FIRST_SYNC_MONTHS + 1):
        month = (cursor.year, cursor.month)
        months.append(month)
        if since_month is not None and month <= since_month:
            break
        cursor = (cursor - timedelta(days=1)).replace(day=1)
    months.reverse()
    return months


async def fetch_recent_chesscom_games(username: str, since_timestamp: int = None) -> List[Dict]:
    """Fetch recent games from Chess.com API"""
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            now = datetime.now(timezone.utc)

            months = chesscom_archive_months(since_timestamp, now)

            games: List[Dict] = []
            for year, month in months:
                url = f"https://api.chess.com/pub/player/{username}/games/{year}/{month:02d}"
                response = await client.get(url, headers={"User-Agent": "ChessCoachAI/1.0"})

                if response.status_code == 404:
                    # No archive for a month the player did not play in.
                    continue
                if response.status_code != 200:
                    logger.warning(
                        f"Chess.com API returned {response.status_code} for {username} {year}/{month:02d}"
                    )
                    continue

                games.extend((response.json() or {}).get("games", []))

            # Filter by timestamp if provided
            if since_timestamp:
                games = [g for g in games if g.get("end_time", 0) > since_timestamp]

            return games

    except Exception as e:
        logger.error(f"Error fetching Chess.com games for {username}: {e}")
        return []


async def fetch_recent_lichess_games(username: str, since_timestamp: int = None) -> List[Dict]:
    """Fetch recent games from Lichess API"""
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            params = {
                # OLDEST-FIRST, and the page size is a backlog drain rate, not
                # a cap on what exists. `since` is a lower bound, so with the
                # default newest-first order a truncated page returns the
                # NEWEST games in the window and hides the oldest ones just
                # above `since` — and the watermark then advances past them.
                # Ascending order makes the page contiguous with the watermark:
                # the newest game returned is the correct next watermark, and
                # whatever was truncated is still above it for the next sync.
                "sort": "dateAsc",
                "max": 50,
                "pgnInJson": "true",
                # Clocks are the ONLY source of per-move think time. With this
                # off, every lichess game imported since launch lost its timing
                # permanently: measured 2026-09-23, 0 of 56 lichess games carried
                # [%clk] against 618 of 625 chess.com games (99%). That silently
                # disabled time management, rushing detection and the patience
                # habit for anyone who plays on lichess.
                "clocks": "true",
                # Same class of bug as `clocks` above, found 2026-11-18.
                # Lichess defaults `opening` to FALSE, so the exported PGN
                # carried no [Opening] and no [ECO] header -- and
                # extract_opening_from_pgn reads headers only. Measured on
                # production: 0 of 2,013 lichess games had an opening name,
                # against 21,846 of 22,274 chess.com games (98.1%), which
                # arrive with an ECOUrl instead.
                #
                # That blank is not cosmetic. Engine 2 records ONE thing from
                # a finished game -- opening exposure -- so a lichess-only
                # player could never record a single skill attempt, and the
                # admin page reported "No Engine 2 skill attempts recorded"
                # for them no matter how many games they had analysed.
                "opening": "true",
                "evals": "false"
            }
            
            if since_timestamp:
                params["since"] = since_timestamp * 1000  # Lichess uses milliseconds
            
            url = f"https://lichess.org/api/games/user/{username}"
            response = await client.get(
                url, 
                params=params,
                headers={
                    "Accept": "application/x-ndjson",
                    "User-Agent": "ChessCoachAI/1.0"
                }
            )
            
            if response.status_code != 200:
                logger.warning(f"Lichess API returned {response.status_code} for {username}")
                return []
            
            # Parse NDJSON
            games = []
            for line in response.text.strip().split("\n"):
                if line:
                    import json
                    games.append(json.loads(line))
            
            return games
            
    except Exception as e:
        logger.error(f"Error fetching Lichess games for {username}: {e}")
        return []


async def fetch_newest_games(username: str, platform: str, count: int) -> List[Dict]:
    """The player's newest games as the platform sends them, newest first.

    For looking at a player, not for importing: fetch_recent_* return oldest
    first because the sync's watermark needs that. Reads as little as it can,
    going back at most as far as a first sync does."""
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            if platform == "lichess":
                response = await client.get(
                    f"https://lichess.org/api/games/user/{username}",
                    params={"max": count},
                    headers={"Accept": "application/x-ndjson", "User-Agent": "ChessCoachAI/1.0"})
                if response.status_code != 200:
                    return []
                return [json.loads(line) for line in response.text.splitlines() if line.strip()]

            games: List[Dict] = []
            for year, month in reversed(chesscom_archive_months(None, datetime.now(timezone.utc))):
                response = await client.get(
                    f"https://api.chess.com/pub/player/{username}/games/{year}/{month:02d}",
                    headers={"User-Agent": "ChessCoachAI/1.0"})
                if response.status_code != 200:
                    continue
                page = (response.json() or {}).get("games", [])
                games.extend(sorted(page, key=lambda g: g.get("end_time", 0), reverse=True))
                if len(games) >= count:
                    break
            return games[:count]
    except Exception as e:
        logger.error(f"Error fetching newest {platform} games for {username}: {e}")
        return []


def _extract_chesscom_termination(game_data: Dict, user_color: str) -> str:
    """
    Extract termination from Chess.com JSON API response.
    Chess.com provides white.result / black.result like: "win", "checkmated", "timeout",
    "resigned", "abandoned", "stalemate", "agreed", "repetition", "insufficient", etc.
    """
    white_result = game_data.get("white", {}).get("result", "")
    black_result = game_data.get("black", {}).get("result", "")

    # Check both sides for the termination type
    for res in [white_result, black_result]:
        r = res.lower()
        if r == "checkmated":
            return "checkmate"
        if r == "timeout":
            return "timeout"
        if r == "resigned":
            return "resignation"
        if r == "abandoned":
            return "abandonment"
        if r == "stalemate":
            return "stalemate"
        if r in ("agreed", "drawbyagreement"):
            return "draw_agreement"
        if r == "repetition":
            return "repetition"
        if r in ("insufficient", "insufficientmaterial"):
            return "insufficient"
        if r == "timevsinsufficient":
            return "timeout"

    # Fallback: try PGN Termination header
    pgn_text = game_data.get("pgn", "")
    if "[Termination " in pgn_text:
        try:
            raw = pgn_text.split('[Termination "')[1].split('"')[0].lower()
            if "time" in raw:
                return "timeout"
            if "checkmate" in raw:
                return "checkmate"
            if "resign" in raw:
                return "resignation"
            if "abandon" in raw:
                return "abandonment"
        except (IndexError, ValueError):
            pass

    return "unknown"


def _extract_lichess_termination(game_data: Dict) -> str:
    """
    Extract termination from Lichess JSON API response.
    Lichess provides a 'status' field: "mate", "resign", "outoftime",
    "stalemate", "draw", "timeout", etc.
    """
    status = game_data.get("status", "").lower()

    mapping = {
        "mate": "checkmate",
        "resign": "resignation",
        "outoftime": "timeout",
        "timeout": "timeout",
        "stalemate": "stalemate",
        "draw": "draw_agreement",
        "aborted": "abandonment",
        "nostart": "abandonment",
    }

    return mapping.get(status, "unknown")


def extract_platform_game_id(game_data: Dict, platform: str) -> Optional[str]:
    """
    The platform's OWN id for a game — lichess's game id, chess.com's numeric
    live/daily id. Stored as `platform_game_id`.

    Dedup used to key on our `url` string plus a byte-equal `pgn`. Both are
    derived, and both failed. Two syncs for one user each ran the existence
    check before either insert landed, and both wrote the game: 13 of one
    user's 127 lichess games were stored twice (measured 2026-10-18, 11 of the
    13 pairs sharing an `imported_at` to the second). The two copies of
    Jl8C0lUw held PGNs of 880 and 2675 bytes — one fetched without clocks — so
    the `pgn` clause could not have matched them either, and both copies were
    analysed, so Stockfish ran twice on one game.

    A platform id plus a unique partial index makes the second write fail
    instead of duplicate, which is the only thing that closes a race.
    """
    if platform == "lichess":
        gid = str(game_data.get("id") or "").strip()
        return gid or None

    # chess.com's JSON carries no id field; it is the last path segment of the
    # game url (https://www.chess.com/game/live/123456789).
    url = game_data.get("url") or ""
    match = re.search(r"/game/(?:live|daily)/(\d+)", url)
    if not match:
        match = re.search(r"/(\d+)/?$", url)
    return match.group(1) if match else None


def platform_identity_from_pgn(pgn: str, platform: str) -> Tuple[Optional[str], Optional[str]]:
    """(platform id, url) read off a PGN's own headers, for an import that
    holds only the PGN (POST /import-games). The url is the one the sync
    stores for the same game. chess.com puts it in [Link] -- its [Site] is just
    "Chess.com" -- and lichess in [Site].

    That import stored neither, and matched an existing game only by a
    byte-equal PGN, so 53 of the 67 games it wrote on 2026-10-26 were second
    copies of games already imported.
    """
    for key in ("Link", "Site"):
        match = re.search(rf'\[{key} "([^"]+)"\]', pgn or "", re.I)
        if not match:
            continue
        url = match.group(1)
        if platform == "lichess":
            found = re.search(r"lichess\.org/(\w{8})", url)
            if found:
                return found.group(1), f"https://lichess.org/{found.group(1)}"
        else:
            gid = extract_platform_game_id({"url": url}, platform)
            if gid:
                return gid, url
    return None, None


def newest_fetch_marker(games: List[Dict], platform: str) -> Optional[int]:
    """
    The timestamp this sync may safely advance its watermark to, in epoch
    SECONDS, taken from the games the API actually returned — never from the
    wall clock.

    `last_game_sync` used to be set to `now()`. Lichess's `since` filters on
    when a game STARTED, and the API does not return a game that is still
    being played, so a game in progress during a sync fell permanently behind
    the watermark. Measured 2026-10-19 on a real account: the user's last game
    started 08:10:15 and ended 08:21:34; the sync ran at 08:14:28 while it was
    still live and stamped 08:14:28. A request with since=08:14:28 now returns
    nothing, while since=08:00:00 still returns that game. It can never be
    fetched again.

    The marker reads the same field the platform's own filter reads, so the
    two can't disagree: lichess `since` compares createdAt, and
    fetch_recent_chesscom_games compares end_time.

    Returns None when nothing came back, and the caller then leaves the
    watermark where it is rather than guessing.
    """
    marks: List[int] = []
    for game in games:
        if platform == "lichess":
            value = game.get("createdAt")
            if isinstance(value, (int, float)) and value > 0:
                marks.append(int(value // 1000))
        else:
            value = game.get("end_time")
            if isinstance(value, (int, float)) and value > 0:
                marks.append(int(value))
    return max(marks) if marks else None


def _fetch_sort_key(item: Dict) -> int:
    """
    When a game finished, in epoch seconds, for ordering the import list
    newest-first across both platforms. lichess reports milliseconds.
    """
    game = item.get("game") or {}
    if item.get("platform") == "lichess":
        value = game.get("lastMoveAt") or game.get("createdAt") or 0
        return int(value // 1000) if isinstance(value, (int, float)) else 0
    value = game.get("end_time") or 0
    return int(value) if isinstance(value, (int, float)) else 0


def should_analyze_game(game: Dict, platform: str) -> bool:
    """
    Determine if a game should be auto-analyzed.
    
    Criteria:
    - Standard chess only (services/standard_chess)
    - Prefer rapid/classical
    - Skip bullet/ultrabullet
    - Skip very short games (<10 moves)
    - Prefer rated games
    """
    if variant_in_platform_game(game, platform):
        return False

    if platform == "chess.com":
        time_class = game.get("time_class", "").lower()
        
        # Skip bullet
        if time_class in SKIP_TIME_CONTROLS:
            return False
        
        # Prefer rapid/classical
        if time_class in PREFERRED_TIME_CONTROLS:
            return True
        
        # Check move count (rough estimate from PGN)
        pgn = game.get("pgn", "")
        move_count = pgn.count(".")
        if move_count < MIN_GAME_MOVES:
            return False
        
        return True
        
    elif platform == "lichess":
        speed = game.get("speed", "").lower()
        
        # Skip bullet
        if speed in SKIP_TIME_CONTROLS:
            return False
        
        # Check move count
        moves = game.get("moves", "").split()
        if len(moves) < MIN_GAME_MOVES * 2:  # Each move is half-move
            return False
        
        # Prefer rated
        return game.get("rated", False)
    
    return False


def select_games_for_analysis(
    games: List[Dict], platform: str, max_games: Optional[int] = MAX_GAMES_PER_DAY
) -> List[Dict]:
    """
    Select the best games to analyze from a list.

    `max_games=None` returns every eligible game uncapped. The sync uses that
    to decide what to IMPORT, because the per-sync cap used to decide both and
    the two are not the same question: at 3 games a day, a player who plays
    ten has seven dropped on the floor, and the watermark then advances past
    them. Capping analysis is a cost decision; capping import is data loss.
    
    Priority:
    1. Rapid/Classical games
    2. Longer games
    3. More recent games
    """
    # Filter eligible games
    eligible = [g for g in games if should_analyze_game(g, platform)]
    
    if not eligible:
        return []
    
    # Sort by preference (most recent first for now)
    if platform == "chess.com":
        eligible.sort(key=lambda g: g.get("end_time", 0), reverse=True)
    elif platform == "lichess":
        eligible.sort(key=lambda g: g.get("lastMoveAt", 0), reverse=True)
    
    return eligible if max_games is None else eligible[:max_games]


# ==================== JOURNEY DASHBOARD DATA ====================

def calculate_weakness_trend(
    weakness_key: str,
    recent_games: List[Dict],  # Last 5 games
    previous_games: List[Dict]  # Previous 5 games (6-10)
) -> Dict[str, Any]:
    """
    Calculate trend for a specific weakness.
    
    Returns:
    {
        "occurrences_recent": 3,
        "occurrences_previous": 5,
        "trend": "improving" | "stable" | "worsening"
    }
    """
    recent_count = 0
    previous_count = 0
    
    for game in recent_games:
        weaknesses = game.get("weaknesses", [])
        for w in weaknesses:
            key = f"{w.get('category', '')}:{w.get('subcategory', '')}"
            if key == weakness_key:
                recent_count += 1
    
    for game in previous_games:
        weaknesses = game.get("weaknesses", [])
        for w in weaknesses:
            key = f"{w.get('category', '')}:{w.get('subcategory', '')}"
            if key == weakness_key:
                previous_count += 1
    
    # Determine trend
    if recent_count < previous_count:
        trend = "improving"
    elif recent_count > previous_count:
        trend = "worsening"
    else:
        trend = "stable"
    
    return {
        "occurrences_recent": recent_count,
        "occurrences_previous": previous_count,
        "trend": trend
    }


def generate_weekly_assessment(
    profile: Dict[str, Any],
    recent_analyses: List[Dict],
    improvement_trend: str
) -> str:
    """
    Generate the coach's weekly assessment paragraph.
    
    Rules:
    - 3-5 sentences max
    - Include: 1 improvement, 1 active habit, 1 focus
    - No chess notation
    - No engine language
    """
    games_count = profile.get("games_analyzed_count", 0)
    top_weaknesses = profile.get("top_weaknesses", [])
    strengths = profile.get("strengths", [])
    
    # Not enough data
    if games_count < 5:
        return "We're still getting to know your game. Play a few more games and I'll have more specific guidance for you."
    
    sentences = []
    
    # Improvement mention
    if improvement_trend == "improving":
        sentences.append("Your recent games show real progress.")
    elif strengths:
        strength = strengths[0]
        strength_name = strength.get("subcategory", "").replace("_", " ")
        sentences.append(f"Your {strength_name} continues to be solid.")
    else:
        sentences.append("Your game is developing steadily.")
    
    # Active habit mention
    if top_weaknesses:
        top_weakness = top_weaknesses[0]
        weakness_name = top_weakness.get("subcategory", "").replace("_", " ")
        score = top_weakness.get("decayed_score", 0)
        
        if score > 3:
            sentences.append(f"We're still working on {weakness_name} - it's showing up regularly.")
        else:
            sentences.append(f"The {weakness_name} pattern is appearing less often now.")
    
    # Focus for next games
    if len(top_weaknesses) > 0:
        focus_weakness = top_weaknesses[0]
        focus_name = focus_weakness.get("subcategory", "").replace("_", " ")
        sentences.append(f"Next focus: keep watching for {focus_name} tendencies.")
    else:
        sentences.append("Keep playing thoughtfully and the patterns will emerge.")
    
    return " ".join(sentences)


def get_current_focus_areas(profile: Dict[str, Any]) -> List[Dict[str, Any]]:
    """
    Get the 2-3 most important habits to focus on.
    
    Returns list of:
    {
        "name": "pin blindness",
        "status": "improving" | "stable" | "needs_attention"
    }
    """
    top_weaknesses = profile.get("top_weaknesses", [])[:3]
    focus_areas = []
    
    for w in top_weaknesses:
        name = w.get("subcategory", "").replace("_", " ")
        score = w.get("decayed_score", 0)
        occurrence_count = w.get("occurrence_count", 0)
        
        # Determine status based on score decay
        if score < occurrence_count * 0.5:
            status = "improving"
        elif score > occurrence_count * 0.8:
            status = "needs_attention"
        else:
            status = "stable"
        
        focus_areas.append({
            "name": name,
            "category": w.get("category", ""),
            "status": status
        })
    
    return focus_areas


def get_resolved_habits(profile: Dict[str, Any]) -> List[Dict[str, Any]]:
    """
    Get habits that are no longer major issues.
    
    Criteria:
    - Score dropped significantly
    - No occurrences in recent games
    - Was previously a top weakness
    """
    # This would need historical data to properly track
    # For now, we check challenge success rate
    
    resolved = []
    challenge_success = profile.get("weakness_challenge_success", {})
    
    for weakness_key, stats in challenge_success.items():
        attempts = stats.get("attempts", 0)
        successes = stats.get("successes", 0)
        
        if attempts >= 5 and successes / attempts > 0.7:
            # Extract name from key
            parts = weakness_key.split(":")
            name = parts[1] if len(parts) > 1 else weakness_key
            name = name.replace("_", " ")
            
            resolved.append({
                "name": name,
                "message": f"{name.title()} is no longer a major issue in your recent games."
            })
    
    return resolved[:3]  # Max 3


def get_reinforced_strengths(profile: Dict[str, Any]) -> List[Dict[str, Any]]:
    """
    Get strengths that are being consistently demonstrated.
    """
    strengths = profile.get("strengths", [])[:3]
    
    return [
        {
            "name": s.get("subcategory", "").replace("_", " "),
            "category": s.get("category", ""),
            "evidence_count": s.get("evidence_count", 0)
        }
        for s in strengths
    ]


async def generate_journey_dashboard_data(
    db,
    user_id: str,
    profile: Dict[str, Any]
) -> Dict[str, Any]:
    """
    Generate all data needed for the Journey Dashboard.
    """
    games_analyzed = profile.get("games_analyzed_count", 0)
    improvement_trend = profile.get("improvement_trend", "stuck")
    
    # Get recent analyses for trend calculation
    recent_analyses = await db.game_analyses.find(
        {"user_id": user_id},
        {"_id": 0, "_cqs_internal": 0}
    ).sort("created_at", -1).limit(10).to_list(10)
    
    # Calculate weakness trends
    weakness_trends = []
    top_weaknesses = profile.get("top_weaknesses", [])[:5]
    
    recent_5 = recent_analyses[:5]
    previous_5 = recent_analyses[5:10]
    
    for w in top_weaknesses:
        weakness_key = f"{w.get('category', '')}:{w.get('subcategory', '')}"
        trend_data = calculate_weakness_trend(weakness_key, recent_5, previous_5)
        
        weakness_trends.append({
            "name": w.get("subcategory", "").replace("_", " "),
            "category": w.get("category", ""),
            **trend_data
        })
    
    # Determine dashboard mode based on game count
    if games_analyzed < 5:
        mode = "onboarding"
    elif games_analyzed < 10:
        mode = "early"
    elif games_analyzed < 20:
        mode = "developing"
    else:
        mode = "established"
    
    return {
        "mode": mode,
        "games_analyzed": games_analyzed,
        "weekly_assessment": generate_weekly_assessment(profile, recent_analyses, improvement_trend),
        "focus_areas": get_current_focus_areas(profile),
        "weakness_trends": weakness_trends,
        "resolved_habits": get_resolved_habits(profile) if mode == "established" else [],
        "strengths": get_reinforced_strengths(profile),
        "improvement_trend": improvement_trend,
        "last_updated": datetime.now(timezone.utc).isoformat()
    }


# ==================== AUTO-ANALYSIS ====================

async def auto_analyze_game(db, user_id: str, game_doc: Dict) -> Optional[Dict]:
    """
    Automatically analyze a game with Stockfish for accuracy + AI coaching.
    Returns the analysis document or None if analysis fails/skipped.
    """
    import os
    import json
    from llm_service import call_llm
    from services.coach_voice_prompt import with_coach_voice
    from player_profile_service import get_or_create_profile, update_profile_after_analysis
    from rag_service import build_rag_context
    from stockfish_service import analyze_game_with_stockfish, QUICK_DEPTH

    ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
    if not ANTHROPIC_API_KEY:
        logger.error("ANTHROPIC_API_KEY not configured - skipping auto-analysis")
        return None
    
    game_id = game_doc.get("game_id")
    pgn = game_doc.get("pgn", "")
    user_color = game_doc.get("user_color", "white")
    
    if not pgn or len(pgn) < 50:
        logger.warning(f"Game {game_id} has invalid PGN - skipping analysis")
        return None

    if variant_in_pgn(pgn):
        logger.info(f"Game {game_id} is a chess variant - not analysed")
        return None
    
    # Check if already analyzed
    existing = await db.game_analyses.find_one({"game_id": game_id})
    if existing:
        logger.info(f"Game {game_id} already analyzed - skipping")
        return None
    
    try:
        # STEP 1: Run Stockfish analysis for accurate move evaluation
        logger.info(f"Running Stockfish analysis for game {game_id}...")
        sf_result = analyze_game_with_stockfish(pgn, user_color, depth=QUICK_DEPTH)
        
        if not sf_result.get("success"):
            logger.warning(f"Stockfish analysis failed for game {game_id}: {sf_result.get('error')}")
            # Continue with GPT-only analysis if Stockfish fails
            sf_stats = {"blunders": 0, "mistakes": 0, "inaccuracies": 0, "best_moves": 0, "accuracy": 0}
            sf_moves = []
        else:
            sf_stats = sf_result.get("user_stats", {})
            sf_moves = sf_result.get("moves", [])
            logger.info(f"Stockfish analysis complete: {sf_stats.get('accuracy')}% accuracy, {sf_stats.get('blunders')} blunders")
        
        # STEP 2: Get user info and profile
        user_doc = await db.users.find_one({"user_id": user_id}, {"_id": 0, "name": 1})
        user_name = user_doc.get("name", "Player") if user_doc else "Player"
        first_name = user_name.split()[0] if user_name else "friend"
        
        profile = await get_or_create_profile(db, user_id, user_name)
        
        # Build memory context
        top_weaknesses = profile.get("top_weaknesses", [])[:3]
        games_analyzed = profile.get("games_analyzed_count", 0)
        
        memory_callouts = []
        for w in top_weaknesses:
            subcat = w.get("subcategory", "").replace("_", " ")
            count = w.get("occurrence_count", 0)
            if count >= 2:
                memory_callouts.append(f"- {subcat}: seen {count} times before")
        
        memory_section = ""
        if memory_callouts:
            memory_section = "COACH MEMORY:\n" + "\n".join(memory_callouts)
        
        # Simplified system prompt for auto-analysis
        system_prompt = f"""You are an experienced chess coach analyzing a game.

{first_name} played as {user_color}. Games analyzed: {games_analyzed}

{memory_section}

Respond with ONLY valid JSON:
{{
    "game_summary": "2-3 sentence summary",
    "blunders": <number>,
    "mistakes": <number>,
    "best_moves": <number>,
    "move_by_move": [
        {{
            "move_number": 1,
            "move": "e4",
            "evaluation": "good|solid|neutral|inaccuracy|mistake|blunder",
            "thinking_pattern": "What was the thinking here",
            "lesson": "Brief lesson if mistake",
            "consider": "What to consider instead"
        }}
    ],
    "identified_weaknesses": [
        {{"category": "tactical", "subcategory": "fork_blindness", "habit_description": "Description"}}
    ],
    "identified_strengths": [
        {{"category": "positional", "subcategory": "good_development", "description": "What they did well"}}
    ],
    "best_move_suggestions": [
        {{"move_number": 10, "best_move": "Nf3", "reason": "Why this was better"}}
    ],
    "focus_this_week": "One thing to work on",
    "voice_script": "30-second spoken summary"
}}

RULES:
- NO engine language (stockfish, centipawns, +0.5)
- Keep explanations SHORT
- Strengths must be POSITIVE (good_development, solid_defense) - NEVER list weaknesses as strengths
- For blunders, suggest the best_move
"""
        
        response = await call_llm(
            system_message=with_coach_voice(system_prompt),
            user_message=f"Analyze this game:\n\n{pgn}",
            model=LLM_MODEL,
            max_tokens=4096,
        )

        response_text = response.strip()
        
        if response_text.startswith("```"):
            response_text = response_text.split("```")[1]
            if response_text.startswith("json"):
                response_text = response_text[4:]
        
        analysis_data = json.loads(response_text)
        
        # Use Stockfish stats for accuracy (prefer over GPT estimates)
        blunders = sf_stats.get("blunders", analysis_data.get("blunders", 0))
        mistakes = sf_stats.get("mistakes", analysis_data.get("mistakes", 0))
        inaccuracies = sf_stats.get("inaccuracies", analysis_data.get("inaccuracies", 0))
        best_moves = sf_stats.get("best_moves", 0) + sf_stats.get("excellent_moves", 0)
        accuracy = sf_stats.get("accuracy", 0)
        avg_cp_loss = sf_stats.get("avg_cp_loss", 0)
        
        # VALIDATION: Ensure analysis is valid before proceeding
        # A valid analysis must have meaningful data
        total_moves = len(sf_moves)
        if total_moves < 5:
            logger.warning(f"Auto-analysis has too few moves ({total_moves}) for game {game_id}")
            return None
        if accuracy == 0 and blunders == 0 and mistakes == 0 and best_moves == 0:
            logger.warning(f"Auto-analysis returned all zeros for game {game_id} - likely failed")
            return None
        
        # Merge Stockfish move data with GPT commentary
        commentary = analysis_data.get("move_by_move", [])
        for sf_move in sf_moves:
            move_num = sf_move.get("move_number")
            # Find matching GPT commentary
            for comm in commentary:
                if comm.get("move_number") == move_num:
                    comm["centipawn_loss"] = sf_move.get("cp_loss", 0)
                    comm["evaluation"] = sf_move.get("evaluation", "neutral")
                    comm["best_move"] = sf_move.get("best_move", "")
                    comm["eval_before"] = sf_move.get("eval_before", 0)
                    comm["eval_after"] = sf_move.get("eval_after", 0)
                    break
        
        # Create analysis document with REAL Stockfish accuracy
        analysis_doc = {
            "analysis_id": f"analysis_{game_id}",
            "game_id": game_id,
            "user_id": user_id,
            "game_summary": analysis_data.get("game_summary", ""),
            "blunders": blunders,
            "mistakes": mistakes,
            "inaccuracies": inaccuracies,
            "best_moves": best_moves,
            "accuracy": accuracy,  # Real Stockfish accuracy
            "avg_cp_loss": avg_cp_loss,
            "stockfish_analysis": {
                "accuracy": accuracy,
                "blunders": blunders,
                "mistakes": mistakes,
                "inaccuracies": inaccuracies,
                "best_moves": sf_stats.get("best_moves", 0),
                "excellent_moves": sf_stats.get("excellent_moves", 0),
                "avg_cp_loss": avg_cp_loss
            },
            "commentary": commentary,  # GPT commentary with Stockfish data merged
            "move_by_move": commentary,  # Keep for backwards compatibility
            "weaknesses": analysis_data.get("identified_weaknesses", []),
            "identified_weaknesses": analysis_data.get("identified_weaknesses", []),
            "strengths": analysis_data.get("identified_strengths", []),
            "best_move_suggestions": analysis_data.get("best_move_suggestions", []),
            "focus_this_week": analysis_data.get("focus_this_week", ""),
            "voice_script_summary": analysis_data.get("voice_script", ""),
            "created_at": datetime.now(timezone.utc).isoformat(),
            "auto_analyzed": True
        }
        
        # STEP 3: Extract critical moments for Coach Reflection
        critical_moments = []
        for move_data in commentary:
            eval_type = move_data.get("evaluation", "").lower()
            if eval_type in ["blunder", "mistake"]:
                # Find the FEN for this position from Stockfish moves
                move_num = move_data.get("move_number")
                fen = None
                best_move = None
                cp_loss = 0
                for sf_move in sf_moves:
                    if sf_move.get("move_number") == move_num:
                        fen = sf_move.get("fen_before")
                        best_move = sf_move.get("best_move")
                        cp_loss = sf_move.get("cp_loss", 0)
                        break
                
                if fen:
                    critical_moments.append({
                        "type": eval_type,
                        "move_number": move_num,
                        "fen": fen,
                        "move_played": move_data.get("move"),
                        "best_move": best_move or move_data.get("consider"),
                        "explanation": move_data.get("lesson", move_data.get("thinking_pattern", "")),
                        "eval_before": move_data.get("eval_before", 0),
                        "eval_after": move_data.get("eval_after", 0),
                        "cp_loss": cp_loss
                    })
        
        # Sort by centipawn loss to find worst moment
        critical_moments.sort(key=lambda x: x.get("cp_loss", 0), reverse=True)
        analysis_doc["critical_moments"] = critical_moments[:3]  # Keep top 3 worst moments
        
        await db.game_analyses.insert_one(analysis_doc)

        # Compute move-time discipline stats (median user pace, critical-
        # move time, rushed/took-time flags). PGN clk tags are required;
        # None means we stay silent rather than fabricate signal.
        move_time_stats = None
        try:
            from services.move_time_analyzer import compute_move_time_stats
            tc_match = re.search(r'\[TimeControl\s+"([^"]*)"\]', pgn or "")
            tc = tc_match.group(1) if tc_match else None
            move_time_stats = compute_move_time_stats(
                pgn, user_color, tc, sf_moves,
            )
        except Exception as mte:
            logger.debug(f"move-time stats skipped for {game_id}: {mte}")

        # Mark game as analyzed; attach move-time stats when available.
        update_set = {"is_analyzed": True}
        if move_time_stats:
            update_set["move_time_stats"] = move_time_stats
        await db.games.update_one(
            {"game_id": game_id},
            {"$set": update_set}
        )

        # Auto-extract training puzzles from blunders
        try:
            from services.puzzle_extraction_service import extract_puzzles_from_game
            await extract_puzzles_from_game(db, game_id, user_id)
        except Exception as puzzle_err:
            logger.warning(f"Puzzle extraction failed for {game_id}: {puzzle_err}")
        
        # Update player profile
        await update_profile_after_analysis(
            db,
            user_id,
            game_id,
            blunders,
            mistakes,
            best_moves,
            analysis_data.get("identified_weaknesses", []),
            analysis_data.get("identified_strengths", [])
        )
        
        # GAMIFICATION: Award XP for auto-analyzed game
        try:
            from gamification_service import add_xp, increment_stat, update_best_accuracy, update_streak
            
            await add_xp(user_id, "game_analyzed")
            await increment_stat(user_id, "games_analyzed")
            
            # Update best accuracy with REAL Stockfish accuracy
            if accuracy > 0:
                await update_best_accuracy(user_id, accuracy)
            
            # Bonus for high accuracy (90%+)
            if accuracy >= 90:
                await add_xp(user_id, "accuracy_90_plus")
            
            # Bonus for no blunders
            if blunders == 0:
                await add_xp(user_id, "no_blunders")
                await increment_stat(user_id, "no_blunders_games")
            
            # Update streak
            await update_streak(user_id)
            
            logger.info(f"Gamification updated for user {user_id}: +25 XP, Stockfish accuracy {accuracy}%")
        except Exception as gam_err:
            logger.warning(f"Gamification error (non-critical): {gam_err}")
        
        logger.info(f"Auto-analysis complete for game {game_id} - Stockfish accuracy: {accuracy}%")
        return analysis_doc
        
    except json.JSONDecodeError as e:
        logger.error(f"Failed to parse AI response for game {game_id}: {e}")
        return None
    except Exception as e:
        logger.error(f"Auto-analysis error for game {game_id}: {e}")
        return None


# ==================== BACKGROUND SYNC JOB ====================

def extract_pgn_from_chesscom_game(game: Dict, username: str) -> Optional[str]:
    """Extract PGN from Chess.com game data"""
    pgn = game.get("pgn", "")
    if not pgn:
        return None
    return pgn


def extract_pgn_from_lichess_game(game: Dict, username: str) -> Optional[str]:
    """Extract PGN from Lichess game data (with pgn field from API)"""
    pgn = game.get("pgn", "")
    if not pgn:
        # Build PGN from moves if pgn not directly available
        moves = game.get("moves", "")
        if not moves:
            return None
        
        # Build basic PGN
        headers = []
        if game.get("id"):
            headers.append(f'[Site "https://lichess.org/{game.get("id")}"]')
        if game.get("players"):
            white = game.get("players", {}).get("white", {}).get("user", {}).get("name", "?")
            black = game.get("players", {}).get("black", {}).get("user", {}).get("name", "?")
            headers.append(f'[White "{white}"]')
            headers.append(f'[Black "{black}"]')
        if game.get("opening"):
            headers.append(f'[Opening "{game.get("opening", {}).get("name", "")}"]')
        
        pgn = "\n".join(headers) + "\n\n" + moves
    
    return pgn


def determine_user_color(game: Dict, platform: str, username: str) -> str:
    """Determine which color the user played"""
    if platform == "chess.com":
        white_player = game.get("white", {}).get("username", "").lower()
        return "white" if white_player == username.lower() else "black"
    else:  # lichess
        white_player = game.get("players", {}).get("white", {}).get("user", {}).get("name", "").lower()
        return "white" if white_player == username.lower() else "black"


def _parse_pgn_date(pgn: str) -> Optional[str]:
    """Parse PGN [UTCDate]/[Date] "YYYY.MM.DD" (+ optional [UTCTime]) into an
    ISO8601 UTC string for game_doc['date_played']. Returns None if absent or
    malformed (e.g. the "????.??.??" placeholder). Prefers UTCDate over Date."""
    if not pgn:
        return None
    dm = re.search(r'\[UTCDate\s+"(\d{4})\.(\d{2})\.(\d{2})"\]', pgn) \
        or re.search(r'\[Date\s+"(\d{4})\.(\d{2})\.(\d{2})"\]', pgn)
    if not dm:
        return None
    tm = re.search(r'\[UTCTime\s+"(\d{2}):(\d{2}):(\d{2})"\]', pgn)
    try:
        if tm:
            return datetime(int(dm.group(1)), int(dm.group(2)), int(dm.group(3)),
                            int(tm.group(1)), int(tm.group(2)), int(tm.group(3)),
                            tzinfo=timezone.utc).isoformat()
        return datetime(int(dm.group(1)), int(dm.group(2)), int(dm.group(3)),
                        tzinfo=timezone.utc).isoformat()
    except (ValueError, TypeError):
        return None


async def import_one_game(db, user_id: str, game_data: Dict, platform: str, username: str) -> Optional[Dict]:
    """Insert one platform game into `games` exactly as the sync does.

    Returns the stored game_doc, or None when there is no PGN, the game is
    already held, or a concurrent sync inserted it first. Extracted
    verbatim from sync_user_games (2026-11-17) so the history backfill
    (scripts/backfill_game_history.py) imports through the same path.
    """
    import uuid

    if variant_in_platform_game(game_data, platform):
        return None

    # Generate unique identifier based on game URL
    if platform == "chess.com":
        game_url = game_data.get("url", "")
        pgn = extract_pgn_from_chesscom_game(game_data, username)
    else:
        game_id = game_data.get("id", "")
        game_url = f"https://lichess.org/{game_id}"
        pgn = extract_pgn_from_lichess_game(game_data, username)
    
    if not pgn:
        logger.warning(f"No PGN found for game from {platform}")
        return None
    
    # Already imported? Ask the platform's own id first, then fall
    # back to the derived url/pgn clauses so rows written before
    # platform_game_id existed are still recognised.
    platform_game_id = extract_platform_game_id(game_data, platform)
    identity_clauses: List[Dict[str, Any]] = []
    if platform_game_id:
        identity_clauses.append({
            "user_id": user_id,
            "platform": platform,
            "platform_game_id": platform_game_id,
        })
    identity_clauses.append({"url": game_url, "user_id": user_id})
    identity_clauses.append({"pgn": pgn, "user_id": user_id})

    existing = await db.games.find_one({"$or": identity_clauses})
    if existing:
        # Stamp the id onto a legacy row the first time we recognise
        # it, so the collection converges on the platform identity
        # without a migration having to reach every document.
        if platform_game_id and not existing.get("platform_game_id"):
            await db.games.update_one(
                {"game_id": existing.get("game_id")},
                {"$set": {"platform_game_id": platform_game_id}},
            )
        return None

    # Determine user's color
    user_color = determine_user_color(game_data, platform, username)
    
    # Create game record
    game_doc = {
        "game_id": str(uuid.uuid4()),
        "user_id": user_id,
        "platform": platform,
        "username": username,
        "pgn": pgn,
        "url": game_url,
        "user_color": user_color,
        "imported_at": datetime.now(timezone.utc).isoformat(),
        "auto_synced": True  # Mark as auto-synced
    }

    # Only ever set when we actually have one. The unique index is
    # partial on {"$exists": True}, and a null would count as a value,
    # so writing null here would make the second id-less game collide
    # with the first.
    if platform_game_id:
        game_doc["platform_game_id"] = platform_game_id

    # Extract player names
    if platform == "chess.com":
        white_player = game_data.get("white", {}).get("username", "")
        black_player = game_data.get("black", {}).get("username", "")
    else:  # lichess
        white_player = game_data.get("players", {}).get("white", {}).get("user", {}).get("name", "")
        black_player = game_data.get("players", {}).get("black", {}).get("user", {}).get("name", "")
    
    game_doc["white_player"] = white_player
    game_doc["black_player"] = black_player
    
    # Also store opponent_name for convenience
    if user_color == "white":
        game_doc["opponent_name"] = black_player or "Opponent"
    else:
        game_doc["opponent_name"] = white_player or "Opponent"

    # Canonical name fields (2026-06-06). Some surfaces read
    # g.opponent / g.white / g.black (Dashboard.jsx 505/586/978,
    # LabV2 nextGame) which were never populated — only the
    # *_player / *_name variants were — so those rendered blank.
    # Populate the canonical fields too so every consumer works
    # regardless of which name it reads. (PROGRESS_BACKLOG #4)
    game_doc["opponent"] = game_doc["opponent_name"]
    game_doc["white"] = white_player
    game_doc["black"] = black_player

    # Persist authoritative game-time ratings at ingestion. Never use
    # the product's 1200 coaching fallback as corpus provenance.
    if platform == "chess.com":
        white_rating = (game_data.get("white") or {}).get("rating")
        black_rating = (game_data.get("black") or {}).get("rating")
    else:
        players = game_data.get("players") or {}
        white_rating = (players.get("white") or {}).get("rating")
        black_rating = (players.get("black") or {}).get("rating")
    if isinstance(white_rating, (int, float)) and white_rating > 0:
        game_doc["white_rating"] = int(white_rating)
    if isinstance(black_rating, (int, float)) and black_rating > 0:
        game_doc["black_rating"] = int(black_rating)

    from services.rating_resolver import resolve_game_user_rating
    rating_result = resolve_game_user_rating(game_doc)
    if rating_result["rating"] is not None:
        game_doc["user_rating"] = rating_result["rating"]
        game_doc["user_rating_source"] = rating_result["source"]

    # date_played — parse PGN [UTCDate]/[Date] "YYYY.MM.DD" (+ [UTCTime]
    # if present). Was never populated, so date sorting/labels had
    # nothing to use. Prefer UTCDate; store ISO8601 UTC.
    game_doc["date_played"] = _parse_pgn_date(pgn)

    # played_at_utc — the TYPED instant, and the only date field any
    # measurement reads. `date_played` above stays exactly as it is:
    # it is a string in three shapes, and ASCII "." sorts above "-",
    # so comparing it puts every chess.com dotted date after every ISO
    # timestamp whatever day it names. That put 407 games on the wrong
    # side of 15 focus windows.
    #
    # Written here because nothing in the product wrote it before --
    # only scripts/backfill_played_at_utc.py did, over history. So
    # every game imported after a migration run had no typed date, and
    # measurement silently skipped it: 1,553 of 17,804 games on
    # 2026-09-26, all imported that month. A migration that has to be
    # re-run after every import is not a migration.
    #
    # services/played_at.derive is the same function the backfill uses,
    # not a copy of its rules. It returns nothing rather than inventing
    # an instant, so an unparseable game stores no date instead of a
    # fabricated one.
    from services.played_at import SRC_NONE, derive

    played_at, played_at_source = derive(
        dict(game_doc, pgn=pgn, platform=platform)
    )
    if played_at is not None and played_at_source != SRC_NONE:
        game_doc["played_at_utc"] = played_at
        game_doc["played_at_source"] = played_at_source
        game_doc["played_at_raw"] = game_doc.get("date_played")

    # Extract additional metadata
    if platform == "chess.com":
        game_doc["time_control"] = game_data.get("time_class", "")
        game_doc["result"] = game_data.get("pgn", "").split("[Result ")[1].split("]")[0].strip('"') if "[Result " in game_data.get("pgn", "") else ""
        # Extract termination from Chess.com API
        game_doc["termination"] = _extract_chesscom_termination(game_data, game_doc.get("user_color", "white"))
    else:
        game_doc["time_control"] = game_data.get("speed", "")
        # Parse PGN [Result "..."] so we store the canonical
        # "1-0"/"0-1"/"1/2-1/2" — the same thing chess.com does.
        # Previously we stored game_data["status"] ("mate"/"resign"/
        # "outoftime"), which broke every downstream W/L/D derivation
        # since nothing else expects those values.
        result_from_pgn = ""
        if "[Result " in pgn:
            try:
                result_from_pgn = pgn.split("[Result ")[1].split("]")[0].strip('"')
            except Exception:
                result_from_pgn = ""
        game_doc["result"] = result_from_pgn or game_data.get("status", "")
        # Extract termination from Lichess API
        game_doc["termination"] = _extract_lichess_termination(game_data)
    
    # Extract opening information from PGN
    opening_info = extract_opening_from_pgn(pgn)
    game_doc["eco"] = opening_info.get("eco")
    game_doc["opening"] = opening_info.get("opening")
    game_doc["opening_name"] = opening_info.get("opening_name")
    game_doc["opening_url"] = opening_info.get("opening_url")
    
    if opening_info.get("opening"):
        logger.info(f"Extracted opening: {opening_info.get('opening')} (ECO: {opening_info.get('eco')})")

    # time_control_category / opponent_rating, written at import for
    # the same reason as played_at_utc above: only a backfill wrote
    # them, so every later import had neither.
    from services.game_context_enricher import fill_missing_context
    fill_missing_context(game_doc)

    # The existence check above is check-then-act: two concurrent syncs
    # both pass it before either insert lands. The unique index is what
    # actually stops the duplicate, so a rejection here is the expected
    # outcome of a race, not an error.
    try:
        await db.games.insert_one(game_doc)
    except DuplicateKeyError:
        logger.info(
            f"Skipped duplicate {platform} game {platform_game_id} for {user_id} "
            f"(already inserted by a concurrent sync)"
        )
        return None

    return game_doc

async def _record_skipped(db, user_id: str, games: List[Dict], platform: str, username: str) -> None:
    """Keep a result record of every game the import skips (bullet, casual,
    very short) in services/skipped_games.COLLECTION, never in `games`. Never
    fails the sync."""
    try:
        from services.skipped_games import store_skipped_games
        n = await store_skipped_games(db, user_id, games, platform, username, should_analyze_game)
        if n:
            logger.info(f"Recorded {n} skipped {platform} games for {user_id}")
    except Exception as e:
        logger.warning(f"skipped-game records not stored for {user_id} ({platform}): {e}")


def link_marked_missing(user_doc: Dict, platform: str, username: str) -> bool:
    """True when we have already asked the platform about this exact name and
    been told it does not exist.

    The stored name is compared, so correcting a typo clears the block without
    anything having to reset it.
    """
    from services.platform_account import LINK_STATE_FIELD

    state = user_doc.get(LINK_STATE_FIELD.get(platform, "")) or {}
    if state.get("state") != "not_found":
        return False
    return str(state.get("username") or "").lower() == (username or "").lower()


async def mark_link_missing(db, user_id: str, platform: str, username: str) -> None:
    from services.platform_account import LINK_STATE_FIELD

    field = LINK_STATE_FIELD.get(platform)
    if not field:
        return
    await db.users.update_one(
        {"user_id": user_id},
        {"$set": {field: {
            "state": "not_found",
            "username": username,
            "checked_at": datetime.now(timezone.utc),
        }}},
    )


async def settle_empty_link(db, user_id: str, platform: str, username: str) -> bool:
    """A linked name that has produced no games at all: ask the platform
    whether the account exists, and stop syncing the name if it does not.

    Why this is needed (2026-12-09): routes/settings.py accepted and stored
    `chess_com_username = "p"` for a real student, and quick_sync_loop then
    selected that account every five minutes for ever, fetching a name that
    cannot exist. Both link endpoints now refuse such a name, but the ones
    already stored -- and names that are deleted or closed later -- still have
    to be settled here.

    Only links with NO imported games are checked, so a name that has ever
    produced a game is never asked about again. If the platform is simply
    unreachable, nothing is written and the next sync tries as usual.

    Returns True when the link was marked dead.
    """
    try:
        has_games = await db.games.count_documents(
            {"user_id": user_id, "platform": platform}, limit=1)
        if has_games:
            # A legacy row under a different spelling of `platform` would only
            # cost one extra profile request; it can never mark a live link
            # dead, because that needs the platform's own 404.
            return False

        from services import platform_account as pa
        if await pa.account_exists(username, platform) != pa.NOT_FOUND:
            return False

        await mark_link_missing(db, user_id, platform, username)
        logger.warning(
            f"{platform} name '{username}' does not exist for {user_id} "
            f"(no games ever imported); the sync will stop retrying it"
        )
        return True
    except Exception as e:
        logger.warning(f"link check failed for {user_id} ({platform}): {e}")
        return False


async def sync_user_games(db, user_id: str, user_doc: Dict) -> int:
    """
    Sync and auto-analyze games for a single user.
    Returns number of games analyzed.
    """
    import uuid

    # Support both field naming conventions (chess_com_username and chesscom_username)
    chesscom_username = user_doc.get("chesscom_username") or user_doc.get("chess_com_username")
    lichess_username = user_doc.get("lichess_username")

    # A name the platform has already told us does not exist is dropped here,
    # which skips its fetch, its skipped-game record and its watermark in one
    # place. quick_sync_loop and run_background_sync both come through this
    # function, so neither retries it.
    if chesscom_username and link_marked_missing(user_doc, "chess.com", chesscom_username):
        logger.info(f"Skipping chess.com name '{chesscom_username}' for {user_id}: no such account")
        chesscom_username = None
    if lichess_username and link_marked_missing(user_doc, "lichess", lichess_username):
        logger.info(f"Skipping lichess name '{lichess_username}' for {user_id}: no such account")
        lichess_username = None

    if not chesscom_username and not lichess_username:
        return 0

    # Get last sync timestamp
    last_sync = user_doc.get("last_game_sync")
    is_first_sync = last_sync is None
    
    if last_sync:
        if isinstance(last_sync, str):
            last_sync = datetime.fromisoformat(last_sync.replace('Z', '+00:00'))
        since_timestamp = int(last_sync.timestamp())
    else:
        # First sync - import last 3 months of games
        since_timestamp = int((datetime.now(timezone.utc) - timedelta(days=INITIAL_IMPORT_MONTHS * 30)).timestamp())
        logger.info(f"First sync for {user_id} - importing last {INITIAL_IMPORT_MONTHS} months of games")

    # Per-platform watermarks. One shared `last_game_sync` cannot be correct
    # for both: lichess `since` compares a game's START time and chess.com is
    # filtered here on its END time, so a single number is too advanced for
    # one of them. These hold the marker taken from the newest game each API
    # actually returned (see newest_fetch_marker). Absent on existing users,
    # who fall back to the shared value, so nothing re-imports on first run.
    # On a first sync the per-platform markers are ignored outright. Both
    # routes/journey.py:297 and routes/settings.py:371 trigger a re-import by
    # setting ONLY `last_game_sync` to None, so a stale per-platform value
    # would otherwise override the 3-month first-sync window and the reconnect
    # would import nothing.
    platform_since = {
        "chess.com": since_timestamp if is_first_sync
        else (user_doc.get("last_game_sync_chesscom") or since_timestamp),
        "lichess": since_timestamp if is_first_sync
        else (user_doc.get("last_game_sync_lichess") or since_timestamp),
    }

    games_to_analyze = []
    
    # Determine how many games to analyze
    # First sync: analyze up to 15 games to build player profile
    # Regular sync: analyze up to 3 games per day
    max_games = INITIAL_GAMES_TO_ANALYZE if is_first_sync else MAX_GAMES_PER_DAY

    if is_first_sync:
        logger.info(f"First sync for {user_id} - will analyze up to {max_games} games to build player profile")
    
    # Markers to advance each platform's watermark to once the loop is done.
    next_marker: Dict[str, int] = {}

    # Every ELIGIBLE game is imported, uncapped. `max_games` now limits only
    # how many get queued for engine analysis below — see
    # select_games_for_analysis for why conflating the two lost games.
    if chesscom_username:
        chesscom_games = await fetch_recent_chesscom_games(chesscom_username, platform_since["chess.com"])
        marker = newest_fetch_marker(chesscom_games, "chess.com")
        if marker is not None:
            next_marker["chess.com"] = marker
        eligible = select_games_for_analysis(chesscom_games, "chess.com", max_games=None)
        for g in eligible:
            games_to_analyze.append({"game": g, "platform": "chess.com", "username": chesscom_username})
        logger.info(f"Found {len(chesscom_games)} Chess.com games, {len(eligible)} eligible to import")
        await _record_skipped(db, user_id, chesscom_games, "chess.com", chesscom_username)
        if not chesscom_games:
            await settle_empty_link(db, user_id, "chess.com", chesscom_username)

    if lichess_username:
        lichess_games = await fetch_recent_lichess_games(lichess_username, platform_since["lichess"])
        marker = newest_fetch_marker(lichess_games, "lichess")
        if marker is not None:
            next_marker["lichess"] = marker
        eligible = select_games_for_analysis(lichess_games, "lichess", max_games=None)
        for g in eligible:
            games_to_analyze.append({"game": g, "platform": "lichess", "username": lichess_username})
        logger.info(f"Found {len(lichess_games)} Lichess games, {len(eligible)} eligible to import")
        await _record_skipped(db, user_id, lichess_games, "lichess", lichess_username)
        if not lichess_games:
            await settle_empty_link(db, user_id, "lichess", lichess_username)

    # Newest first across both platforms, so the analysis budget below spends
    # itself on the games the player just finished rather than the oldest ones
    # in the window.
    games_to_analyze.sort(key=lambda item: _fetch_sort_key(item), reverse=True)
    analysis_budget = max_games

    analyzed_count = 0
    imported_count = 0

    # Read ONCE per sync, not once per game: the guard keeps a single row per
    # user, so this is one find_one however many games came back. It names the
    # game the student finished on our own board in the last hour, if there is
    # one, and None the rest of the time -- which is nearly always.
    _just_finished_here = await just_finished_game(db, user_id)
    if _just_finished_here:
        logger.info(
            "sync: %s just finished lichess game %s on our board; it goes to "
            "the front of the analysis queue",
            user_id, _just_finished_here,
        )

    for _queue_index, item in enumerate(games_to_analyze):
        try:
            game_doc = await import_one_game(db, user_id, item["game"], item["platform"], item["username"])
            if game_doc is None:
                continue

            imported_count += 1
            logger.info(f"Auto-synced game {game_doc['game_id']} for user {user_id} from {item['platform']}")

            # Analysis is capped; importing is not. Games past the budget are
            # stored and stay unanalysed, which a later sync or a manual
            # request can pick up — they are no longer dropped unseen.
            if analysis_budget <= 0:
                continue
            analysis_budget -= 1

            # Queue the game for analysis by the worker
            try:
                existing_queue = await db.analysis_queue.find_one({"game_id": game_doc['game_id']})
                if not existing_queue:
                    # PRIORITY (2026-09-16). This row used to carry no
                    # priority at all. The worker sorts
                    # [("priority", -1), ("queued_at", 1)] and MongoDB sorts a
                    # missing field as null, which under DESC sorts LAST — so
                    # a brand-new user's imported games went to the very back
                    # of the global queue, behind every other job in the
                    # system including month-old pending rows. Farhan Hassan
                    # onboarded with 45 games and waited ~1h39m for them at
                    # ~4.5 min/game; his first review was one of the last
                    # things to arrive rather than one of the first.
                    #
                    # A first sync outranks live games (10) because onboarding
                    # is the one moment the product has to be fast. Later
                    # syncs sit at 5: ahead of bulk/backfill, behind a game
                    # the player just finished and is waiting on.
                    #
                    # games_to_analyze is newest-first (see
                    # select_games_for_analysis, which sorts reverse=True), so
                    # the index boost makes the most recent games analyse
                    # first — the player opens their latest game, not their
                    # oldest.
                    # A live game (priority 10) is one the player has just
                    # finished and is waiting on, so a routine background sync
                    # must stay BELOW it: base 5 with the boost capped at 4
                    # gives 5..9. A first sync is the exception and outranks
                    # everything, because onboarding is the one moment the
                    # product has to feel fast.
                    if is_first_sync:
                        _base_priority, _max_boost = 20, 10
                    else:
                        _base_priority, _max_boost = 5, 4
                    _recency_boost = max(0, _max_boost - _queue_index)
                    _priority = _base_priority + _recency_boost
                    # A game the player finished on lichess or chess.com a few
                    # minutes ago is a live game too: it is the one they open
                    # the app to see. It used to sit at 5..9 behind every
                    # priority-10 job; on 2026-11-09 Mohit's just-finished game
                    # had 46 jobs ahead of it, about five hours at the worker
                    # rate that day. A routine sync still stays at 5..9 for
                    # anything older.
                    if not is_first_sync and is_fresh_game(game_doc.get("played_at_utc")):
                        _priority = max(_priority, LIVE_GAME_PRIORITY)
                    # THE game he just played on OUR board, and is waiting on
                    # right now with a panel that says "your review opens the
                    # moment it ends". Priority 10 did not deliver that: it
                    # loses to any first-sync row (20..30), and the express
                    # worker takes nothing under 100
                    # (ANALYSIS_MIN_PRIORITY=100 on prod), so this game got
                    # neither the fast worker nor the >=100 speed-ups --
                    # the early first-moment publish (analysis_worker.py) and
                    # the wider engine fan-out. It goes in at the same
                    # priority as a new student's first game.
                    #
                    # It is at most ONE game per student by construction: the
                    # guard upserts its row on user_id, so it names only the
                    # most recent game. `just_finished_game` additionally
                    # refuses a game still being played, and one finished
                    # longer than an hour ago, so a re-sync days later cannot
                    # promote it again.
                    _rushed = bool(
                        _just_finished_here
                        and game_doc.get("platform_game_id") == _just_finished_here
                    )
                    if _rushed:
                        _priority = max(_priority, FIRST_GAME_PRIORITY)
                    queue_item = {
                        "game_id": game_doc['game_id'],
                        "user_id": user_id,
                        "pgn": game_doc.get("pgn", ""),
                        "user_color": game_doc.get("user_color", "white"),
                        "status": "pending",
                        "priority": _priority,
                        "queued_at": datetime.now(timezone.utc).isoformat(),
                        "auto_synced": True
                    }
                    if _rushed:
                        # The same hold a first game gets, so the express
                        # worker has its moment to pick this up before a
                        # 1-CPU worker does (services/first_game.express_hold).
                        queue_item.update(express_hold())
                    await db.analysis_queue.insert_one(queue_item)
                    logger.info(f"Queued game {game_doc['game_id']} for analysis")
                    analyzed_count += 1
            except Exception as queue_error:
                logger.error(f"Failed to queue game {game_doc['game_id']}: {queue_error}")
            
        except Exception as e:
            logger.error(f"Error auto-syncing game for {user_id}: {e}")
    
    # Advance each watermark to the newest game that platform actually
    # returned — never to now(). The old guard here only skipped the update
    # when nothing imported at all, which does not help the case that loses
    # games: one game finishes and imports while a second is still being
    # played, so the stamp jumps past the live game's start time and it can
    # never be fetched again. A platform that returned nothing keeps its
    # watermark, so an in-progress game stays inside the next window.
    if next_marker:
        watermark_update: Dict[str, Any] = {}
        if "chess.com" in next_marker:
            watermark_update["last_game_sync_chesscom"] = next_marker["chess.com"]
        if "lichess" in next_marker:
            watermark_update["last_game_sync_lichess"] = next_marker["lichess"]
        # Keep the shared field for back-compat (it is also the first-sync
        # sentinel), derived from the same data rather than the clock.
        watermark_update["last_game_sync"] = datetime.fromtimestamp(
            max(next_marker.values()), timezone.utc
        ).isoformat()
        await db.users.update_one({"user_id": user_id}, {"$set": watermark_update})
        logger.info(
            f"Advanced watermarks for {user_id} to {next_marker} "
            f"after importing {imported_count} games"
        )
    
    # Send notifications if games were synced
    if analyzed_count > 0:
        user_name = user_doc.get("name", "Chess Player").split()[0]
        platform_name = "Chess.com" if chesscom_username else "Lichess"
        
        # Customize message for first sync vs regular sync
        if is_first_sync:
            title = "🎉 Welcome! Your Chess Profile is Ready"
            message = f"We analyzed {analyzed_count} of your games from {platform_name}. Your personalized coaching insights are ready!"
        else:
            title = "♟️ New Game Analyzed"
            message = f"{analyzed_count} game{'s' if analyzed_count > 1 else ''} from {platform_name} analyzed. Tap to see your insights!"
        
        # Store in-app notification
        try:
            notification_doc = {
                "user_id": user_id,
                "type": "game_analyzed",
                "title": title,
                "message": message,
                "data": {"count": analyzed_count, "platform": platform_name, "is_first_sync": is_first_sync},
                "read": False,
                "created_at": datetime.now(timezone.utc).isoformat()
            }
            await db.notifications.insert_one(notification_doc)
            logger.info(f"Created in-app notification for {user_id}: {analyzed_count} games analyzed")
        except Exception as e:
            logger.warning(f"Failed to create in-app notification: {e}")
        
        # Send push notification
        try:
            from server import send_push_notification
            await send_push_notification(
                user_id=user_id,
                title="♟️ New Game Analyzed",
                body=f"{analyzed_count} game{'s' if analyzed_count > 1 else ''} from {platform_name} analyzed. Tap to see insights!",
                data={"type": "game_analyzed", "count": analyzed_count}
            )
        except Exception as e:
            logger.warning(f"Failed to send push notification: {e}")
        
        # Send email notification
        try:
            from email_service import send_game_analyzed_notification, is_email_configured
            
            if is_email_configured():
                # Check if user has email notifications enabled
                email_prefs = user_doc.get("email_notifications", {})
                if email_prefs.get("game_analyzed", True):  # Default to True
                    user_email = user_doc.get("email")
                    
                    await send_game_analyzed_notification(
                        user_email=user_email,
                        user_name=user_name,
                        games_count=analyzed_count,
                        platform=platform_name,
                        key_insights=[]  # Can be populated with actual insights later
                    )
        except Exception as e:
            logger.warning(f"Failed to send email notification: {e}")
    
    return analyzed_count


async def run_background_sync(db):
    """
    Background job to sync games for all users with linked accounts.
    Should be called periodically (every 6-12 hours).
    """
    # Find users with linked accounts (support both field naming conventions)
    users = await db.users.find({
        "$or": [
            {"chess_com_username": {"$exists": True, "$nin": [None, ""]}},
            {"chesscom_username": {"$exists": True, "$nin": [None, ""]}},
            {"lichess_username": {"$exists": True, "$nin": [None, ""]}}
        ]
    }).to_list(1000)
    
    total_analyzed = 0
    
    for user_doc in users:
        try:
            count = await sync_user_games(db, user_doc["user_id"], user_doc)
            total_analyzed += count
        except Exception as e:
            logger.error(f"Error syncing games for user {user_doc['user_id']}: {e}")
    
    logger.info(f"Background sync complete: {total_analyzed} games analyzed for {len(users)} users")
    return total_analyzed
