"""Today's tasks: the daily coach plan (docs/daily_coach_plan_scope.md).

Each day a player gets a short list. Steps he has not started are picked
again on every open (the living plan, `_repicked`); what he touched stays:
  fix       - this week's plan work from his own games (or his last game)
  new       - one new thing a day, never one already done: a tactic idea from
              the Lichess ladder (data/daily_themes.json), a trap his own games
              reach, or an opening / endgame lesson at his level
  look_back - one position on an idea he learned a few days ago
  develop   - once a week: work out a line without moving the pieces
              (/calculation-test) or say what the opponent will play (/probe)
  play      - games at the clock that suits him, or the lesson's position

The long list is stored; the size he picks (short / normal / long) is how many
of its tasks are shown, so changing size never reshuffles the day. A task is
done when its proof exists: puzzles solved on its topic today, games played at
its clock today, or the page opened. Fix ticks are written to the weekly plan's
own record (plan_activity), so the plan card and the day card never disagree.

Pure functions take everything they need; the async functions read and write.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import date, datetime, time, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

COLLECTION = "daily_plans"
SIZES = {"short": 2, "normal": 3, "long": 4}
DEFAULT_SIZE = "normal"
DEFAULT_TZ = "Asia/Kolkata"

# Provisional until measured on the coach-pages players (scope, open question 1).
THEME_PUZZLES = 6
# Days after an idea is learned that it comes back as a look back (open question 3).
LOOK_BACK_DAYS = (3, 10)
CLOCK_GAMES = 2

# A theme is offered only where Lichess has plenty of its puzzles inside the
# player's own puzzle window (topic_practice_themes.rating_window), so the
# task never runs dry, and only where its typical puzzle is not far below him
# (scope, open question 2: the start of the ladder is provisional).
MIN_THEME_SUPPLY = 200
THEME_FLOOR_BELOW = 400

DATA = Path(__file__).resolve().parent.parent / "data"
_SUPPLY: Dict[str, Dict[int, int]] = {}
_TREE: Dict[str, dict] = {}
_TC = re.compile(r'\[TimeControl "(\d+)\+(\d+)"\]')

LESSON_KINDS = ("opening", "endgame", "trap_set")
LESSON_WORDS = {
    "opening": "An opening lesson at your level.",
    "endgame": "An endgame lesson at your level.",
    "trap_set": "Traps in an opening at your level.",
}
# The same, for a lesson the picker chose outside his rating window (a missed
# idea below his level): "at your level" would not be true.
LESSON_WORDS_ANY_LEVEL = {
    "opening": "An opening lesson.",
    "endgame": "An endgame lesson.",
    "trap_set": "Traps in an opening.",
}
TRAP_WORDS = {
    "caught": "This trap has caught you before. Learn the line so you see it coming.",
    "waiting": "Your games reach this trap. Learn it before an opponent uses it on you.",
    "could_set": "Your games reach this trap. Learn the line and set it.",
}


# --------------------------------------------------------------------------
# Data
# --------------------------------------------------------------------------
def theme_supply() -> Dict[str, Dict[int, int]]:
    """theme -> {100-point rating bucket: puzzles}, counted over all of
    lichess_puzzles (data/daily_theme_supply.json)."""
    if not _SUPPLY:
        raw = json.loads((DATA / "daily_theme_supply.json").read_text(encoding="utf-8"))
        for theme, buckets in raw.get("supply", raw).items():
            if isinstance(buckets, dict):
                _SUPPLY[theme] = {int(b): int(n) for b, n in buckets.items()}
    return _SUPPLY


def supply_in_window(theme: str, low: int, high: int) -> int:
    return sum(n for b, n in theme_supply().get(theme, {}).items() if b + 99 >= low and b <= high)


def skill_tree() -> Dict[str, dict]:
    if not _TREE:
        raw = json.loads((DATA / "coaching" / "skill_tree.json").read_text(encoding="utf-8"))["skills"]
        _TREE.update({k: v for k, v in raw.items() if isinstance(v, dict)})
    return _TREE


# --------------------------------------------------------------------------
# Day and time zone
# --------------------------------------------------------------------------
def zone(tz_name: Optional[str]):
    from zoneinfo import ZoneInfo

    try:
        return ZoneInfo(str(tz_name or DEFAULT_TZ))
    except Exception:
        return ZoneInfo(DEFAULT_TZ)


def local_day(now: datetime, tz) -> date:
    return now.astimezone(tz).date()


def day_bounds_utc(day: date, tz) -> Tuple[datetime, datetime]:
    start = datetime.combine(day, time.min, tzinfo=tz)
    return start.astimezone(timezone.utc), (start + timedelta(days=1)).astimezone(timezone.utc)


def week_days(day: date) -> List[date]:
    monday = day - timedelta(days=day.weekday())
    return [monday + timedelta(days=i) for i in range(7)]


# --------------------------------------------------------------------------
# Candidates for "new"
# --------------------------------------------------------------------------
def theme_candidates(rating: Optional[int], done_ids: set, priority: Sequence[str] = ()) -> List[Dict[str, Any]]:
    """Ideas he misses in his own games first (`priority`, from
    services/idea_knowledge.py), whatever their place on the ladder; then the
    ladder from his level."""
    from services.topic_practice_themes import daily_themes, rating_window

    low, high = rating_window(rating)
    level = rating or 1200
    themes = daily_themes()
    rows = [themes[k] for k in priority if k in themes] + [r for r in themes.values() if r["key"] not in priority]
    out = []
    for row in rows:
        item_id = f"theme:{row['key']}"
        if item_id in done_ids:
            continue
        if row["key"] not in priority and row["median"] < level - THEME_FLOOR_BELOW:
            continue
        if supply_in_window(row["theme"], low, high) < MIN_THEME_SUPPLY:
            continue
        out.append({
            "id": item_id, "kind": "theme", "title": row["title"], "text": row["idea"],
            "action": "puzzles", "topic": f"theme-{row['key']}", "count": THEME_PUZZLES,
            "url": f"/training/theme/theme-{row['key']}?count={THEME_PUZZLES}&from=today",
        })
    return out


def trap_candidates(traps: Optional[Mapping[str, Sequence[Mapping[str, Any]]]], done_ids: set) -> List[Dict[str, Any]]:
    out = []
    # A trap he has already SET and sprung is not something to learn. The case
    # lists are built per game, so one trap can sit under `sprang` for the game
    # he won with it and under `could_set` for another game that only reached
    # it -- and then the card said "Learn the line and set it" about a trap he
    # had already won with (S11, Petroff Marshall, G-S11-22; board check
    # 17 Dec). `caught` and `waiting` are the other side of the board, which is
    # a different lesson, so they are left alone.
    sprung = {t.get("key") for t in ((traps or {}).get("sprang") or ()) if t.get("key")}
    for case in ("caught", "waiting", "could_set"):
        for t in (traps or {}).get(case) or ():
            item_id = f"trap:{t.get('key')}"
            url = t.get("school_url") or t.get("practice_url")
            if not t.get("key") or not url or item_id in done_ids or any(o["id"] == item_id for o in out):
                continue
            if case == "could_set" and t.get("key") in sprung:
                continue
            out.append({"id": item_id, "kind": "trap", "title": f"A trap: {t.get('name')}",
                        "text": TRAP_WORDS[case], "action": "open", "url": url,
                        "practice_url": t.get("practice_url")})
    return out


@lru_cache(maxsize=1)
def _curriculum_keys_by_name() -> Dict[str, str]:
    """slug(opening name) -> the curriculum key the lesson nodes point at.

    family_of slugs the NAME ("Caro-Kann Defense" -> caro_kann_defense) while a
    lesson node's content_ref is the curriculum's own key (caro_kann). They are
    equal for some openings and not for others, so matching on the slug matched
    nothing for exactly the openings whose names carry a suffix -- and a
    no-match here is silent: the student just keeps getting the rating pick.
    """
    from services.opening_coach import _slug
    from services.opening_unified_source import get_unified_source

    out: Dict[str, str] = {}
    try:
        # Every opening, not the 25-entry theory-tree view: an opening missing
        # from the map simply never matches, and nothing says so.
        tree = get_unified_source().get_all_openings()
    except Exception:  # pragma: no cover - the ladder still works without it
        return out
    for key, node in (tree or {}).items():
        if isinstance(node, Mapping) and node.get("name"):
            out.setdefault(_slug(str(node["name"])), key)
    return out


def _curriculum_key(name: Optional[str]) -> Optional[str]:
    if not name:
        return None
    from services.opening_coach import _slug

    return _curriculum_keys_by_name().get(_slug(str(name)))


@lru_cache(maxsize=1)
def _moves_by_opening() -> Dict[str, tuple]:
    """slug(opening name) -> the moves of the line that reaches it.

    Off Lichess's own list (3,865 names), because the curriculum has 79 and a
    game's stored opening name is usually not one of them. The whole line, not
    just the first move: which lesson a player belongs in is decided by his
    SECOND and third moves, not his first. S11 opens 1.d4 and so does the
    London lesson, but his line goes 2.c4 (King's Indian Averbakh, Nimzo,
    Slav) and the London goes 2.Bf4, so first-move matching put him in the
    wrong one.
    """
    import json

    from services.lichess_openings_local import DATA
    from services.opening_coach import _slug

    out: Dict[str, tuple] = {}
    try:
        rows = json.loads(DATA.read_text(encoding="utf-8"))["openings"]
    except Exception:  # pragma: no cover - the ladder still works without it
        return out
    for o in rows:
        moves = tuple(m for m in str(o.get("pgn") or "").split() if not m.endswith("."))
        if not moves:
            continue
        for name in (o.get("name"), o.get("family")):
            if name:
                out.setdefault(_slug(str(name)), moves)
    return out


def _side_moves(line: Sequence[str], side: str) -> tuple:
    """Just the moves one side played, in order."""
    start = 0 if side == "white" else 1
    return tuple(line[start::2])


# How many of HIS OWN moves are compared, and how many must agree.
#
# Three compared, because two is not enough to tell openings apart: the Ruy
# and the Italian both go e4 then Nf3 and only part at the third move, so at
# two S11's Italian games scored him as a Ruy player, which he is not.
# Two required, because a line that offers only one of his moves cannot be
# evidence of anything: the Englund response is d4 and nothing else, so at a
# floor of one it matched every d4 game he has ever played.
REPERTOIRE_PREFIX = 3
REPERTOIRE_MIN_AGREE = 2


def reaches_line(game_line: Sequence[str], lesson_line: Sequence[str], side: str) -> bool:
    """Did this game go down this lesson's line, as far as his own moves show?"""
    his = _side_moves(game_line, side)
    book = _side_moves(lesson_line, side)
    k = min(REPERTOIRE_PREFIX, len(his), len(book))
    return k >= REPERTOIRE_MIN_AGREE and his[:k] == book[:k]


def opening_line_of(name: Optional[str]) -> tuple:
    """The moves of an opening, by name. () when the name is not known."""
    if not name:
        return ()
    from services.opening_coach import _slug, family_of

    table = _moves_by_opening()
    fam = (family_of(str(name)) or {}).get("name")
    for candidate in (name, fam):
        if candidate and _slug(str(candidate)) in table:
            return table[_slug(str(candidate))]
    # Lichess and the curriculum do not always spell an opening the same way
    # ("Petrov Defense" here, "Petrov's Defense" there), and a miss is silent,
    # so fall back to the curriculum's own main_line for the names it knows.
    for candidate in (name, fam):
        line = _main_lines().get(_curriculum_key(candidate) or "")
        if line:
            return line
    return ()


def opening_move_of(name: Optional[str]) -> Optional[str]:
    """The first move of an opening, by name ("King's Indian Defense" -> d4)."""
    line = opening_line_of(name)
    return line[0] if line else None


@lru_cache(maxsize=1)
def _main_lines() -> Dict[str, tuple]:
    """curriculum key -> its main line, as a tuple of SAN moves."""
    from services.opening_unified_source import get_unified_source

    try:
        allo = get_unified_source().get_all_openings()
    except Exception:  # pragma: no cover
        return {}
    out: Dict[str, tuple] = {}
    for key, node in (allo or {}).items():
        if not isinstance(node, Mapping):
            continue
        line = node.get("main_line") or []
        if isinstance(line, str):
            line = line.split()
        if line:
            out[key] = tuple(str(m) for m in line)
    return out


REPERTOIRE_GAMES = 40


def repertoire_refs(games: Sequence[Mapping[str, Any]]) -> Dict[str, Dict[str, int]]:
    """curriculum key -> {side he plays it from: how many of his games reach
    that lesson's line}, out of his own GAMES.

    STANDING RULE (feedback_adaptive_by_evidence_not_rating): teach what the
    student's games show; rating is the fallback for a student with no games.
    Two readings of the same games, because the opening NAME alone is not
    enough:
      * by name -- "he plays the Caro-Kann as Black";
      * by MOVE ORDER -- how many of his games go down each lesson's line,
        comparing his own moves. Every one of S11's fourteen 1.d4 games as
        White is named after a system Black chooses (King's Indian,
        Nimzo-Indian, Slav), so matching by name finds a white-side 1.d4
        player nothing at all, and matching only the FIRST move cannot tell
        the London (2.Bf4) from the Queen's Gambit (2.c4) -- his games play
        2.c4 fourteen times out of fourteen.

    The count is what ranks his own openings against each other, so the
    lesson he most often actually plays comes first.
    """
    out: Dict[str, Dict[str, int]] = {}
    mine: List[tuple] = []
    for g in games[:REPERTOIRE_GAMES]:
        if not isinstance(g, Mapping):
            continue
        side = str(g.get("user_color") or "").strip().lower()
        name = str(g.get("opening") or "").strip()
        if side not in ("white", "black") or not name:
            continue
        from services.opening_coach import family_of

        key = _curriculum_key((family_of(name) or {}).get("name"))
        if key:
            out.setdefault(key, {}).setdefault(side, 0)
        line = opening_line_of(name)
        if line:
            mine.append((side, line))
    colours = _curriculum_colors()
    for key, book in _main_lines().items():
        colour = colours.get(key)
        if colour not in ("white", "black"):
            continue
        n = sum(1 for side, line in mine if side == colour and reaches_line(line, book, colour))
        if n:
            out.setdefault(key, {})[colour] = n
    return out


def opening_move_counts(games: Sequence[Mapping[str, Any]], side: str) -> Dict[str, int]:
    """His second moves as `side`, counted. Reporting only -- how the pick is
    explained to a coach ("2.c4 in 14 of 14")."""
    out: Dict[str, int] = {}
    for g in games:
        if not isinstance(g, Mapping) or str(g.get("user_color") or "").lower() != side:
            continue
        his = _side_moves(opening_line_of(str(g.get("opening") or "")), side)
        if len(his) >= 2:
            out[his[1]] = out.get(his[1], 0) + 1
    return out


async def student_repertoire(db, user_id: str) -> Dict[str, set]:
    """His repertoire from the `games` collection: one indexed read by
    user_id of his recent games' opening + colour. Never game_analyses."""
    try:
        return repertoire_refs(await _his_games(db, user_id))
    except Exception:  # pragma: no cover - the ladder falls back to rating
        logger.warning("[daily_plan] repertoire read failed for %s", user_id, exc_info=True)
        return {}


def own_opening_refs(file: Mapping[str, Any]) -> Dict[str, Dict[str, int]]:
    """curriculum key -> {side he plays it from: 0}, out of his own games.

    Same shape as repertoire_refs but with no counts: the coach file does not
    say how often, so these rank among themselves by tier as they always did.

    STANDING RULE (feedback_adaptive_by_evidence_not_rating): teach what the
    student's own games show. Rating is the fallback for a student with no
    games, not the picker. Read from the coach file, so this costs no query.

    This is a FLOOR, not his whole repertoire: `openings` holds the lines a
    measured habit was found in, plus his last game. A student can play an
    opening that shows up in neither, and then nothing here matches and the
    ladder falls back to the rating order, as it does for a new student.
    """
    from services.opening_coach import family_of

    out: Dict[str, Dict[str, int]] = {}
    rows = list(file.get("openings") or [])
    last = file.get("last_game") or {}
    if last.get("opening"):
        rows.append({"line": last.get("opening"), "side": last.get("user_color")})
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        fam = family_of(str(row.get("line") or "")) or {}
        key = _curriculum_key(fam.get("name")) or fam.get("family_key")
        if not key:
            continue
        side = str(row.get("side") or "").strip().lower()
        out.setdefault(key, {})
        if side in ("white", "black"):
            out[key].setdefault(side, 0)
    return out


@lru_cache(maxsize=1)
def _curriculum_colors() -> Dict[str, str]:
    """curriculum key -> the side that entry is written for (its `color`)."""
    from services.opening_unified_source import get_unified_source

    # get_all_openings, not get_theory_tree: the tree is a filtered view of 25
    # entries and drops `color` entirely, so reading it returned None for
    # every opening and the side check quietly did nothing.
    try:
        allo = get_unified_source().get_all_openings()
    except Exception:  # pragma: no cover
        return {}
    return {k: str(v["color"]).lower() for k, v in (allo or {}).items()
            if isinstance(v, Mapping) and v.get("color")}


def _lesson_side(skill_id: str, content_ref: Optional[str] = None) -> Optional[str]:
    """The side an opening lesson TEACHES: off its id (opening_italian_black),
    else off the curriculum entry's own `color`.

    The id carries a side for only a handful of nodes, so without the second
    half a student who MEETS an opening counted as a perfect match for the
    lesson written for the player who chooses it. S11 is White against both
    the Petroff and the King's Indian and both of those entries are written
    for Black, so he would have been handed Black's repertoire. Where the
    curriculum has both sides it says so (italian_game / italian_game_black);
    where it does not, there is no lesson for his side and the ranking should
    show that rather than hide it.
    """
    for side in ("white", "black"):
        if skill_id.endswith(f"_{side}"):
            return side
    return _curriculum_colors().get(content_ref or "")


def in_window(node: Mapping[str, Any], rating: Optional[int]) -> bool:
    level = rating or 1200
    return int(node.get("rating_min") or 0) <= level <= int(node.get("rating_max") or 9999)


def lesson_for_skill(skill_id: str, node: Optional[Mapping[str, Any]] = None,
                     rating: Optional[int] = None) -> Optional[Dict[str, Any]]:
    """The one lesson task for a skill-tree id, with no rating window, or
    None when the skill is not a lesson. Outside his window the words drop
    "at your level"."""
    from services.today_composer import _action_for_band

    node = node if node is not None else skill_tree().get(skill_id)
    kind = (node or {}).get("kind")
    if kind not in LESSON_KINDS:
        return None
    words = LESSON_WORDS[kind] if in_window(node, rating) else LESSON_WORDS_ANY_LEVEL[kind]
    href = _action_for_band("intermediate", {"kind": kind, "content_ref": node.get("content_ref") or "",
                                             "skill_id": skill_id})["href"]
    return {"id": f"lesson:{skill_id}", "kind": "lesson", "title": node.get("label") or skill_id,
            "text": words, "action": "open", "url": href,
            "tier": node.get("tier") or 0}


def lesson_candidates(rating: Optional[int], done_ids: set,
                      own: Optional[Mapping[str, set]] = None) -> List[Dict[str, Any]]:
    """The old ladder's lessons: inside the student's rating window, with an
    opening his own games show ahead of one picked by rating."""
    own = own or {}
    out = []
    for skill_id, node in skill_tree().items():
        if f"lesson:{skill_id}" in done_ids:
            continue
        # An opening his own games show is offered even when the lesson's band
        # sits below his rating, and THAT is the rule working: at 1800+ every
        # white-side 1.d4 lesson the curriculum has (London 1000-1499, Queen's
        # Gambit 1400-1799) is out of his window, so a window-first ladder can
        # only ever answer a 1.d4 player with somebody else's opening. His
        # games beat his rating; lesson_for_skill already drops "at your
        # level" from the words for this exact case.
        ref = node.get("content_ref") or ""
        sides = own.get(ref)
        side = _lesson_side(skill_id, ref)
        his = bool(sides and (side is None or side in sides))
        if not his and not in_window(node, rating):
            continue
        lesson = lesson_for_skill(skill_id, node, rating)
        if not lesson:
            continue
        # 0 = an opening he plays, from the side he plays it. 1 = everything
        # else, which keeps the old rating/tier order among itself.
        #
        # ONLY a same-side lesson counts as his. A lesson written for the
        # other side is his opponent's repertoire: serving the Black Petroff
        # to a player who MEETS the Petroff as White, under the words "an
        # opening lesson", teaches him the wrong half of the board. It is not
        # removed from the ladder -- it keeps its rating position, so the
        # fallback is exactly what it was -- it just never counts as his.
        # A "how to play against X" lesson is a separate idea, filed.
        # Among his own openings, the one his games actually reach most
        # often comes first; tier only breaks a tie.
        reach = sides.get(side) if (his and isinstance(sides, Mapping) and side) else 0
        out.append({**lesson, "fit": 0 if his else 1, "reach": reach or 0})
    # An opening he plays, from his side, comes first. Everything else --
    # openings he does not play, the other side of ones he does, and every
    # endgame lesson, which carries no opening at all -- keeps the old tier
    # order behind them.
    out.sort(key=lambda o: (o["fit"], -o["reach"], o["tier"]))
    return out


NEW_KINDS = ("game", "theme", "trap", "lesson")


def kind_order(history: Sequence[Mapping[str, Any]]) -> List[str]:
    """New kinds take turns: the one served longest ago (or never) first,
    ties in NEW_KINDS order."""
    last: Dict[str, str] = {}
    for doc in history:
        for t in doc.get("tasks") or []:
            if t.get("slot") == "new" and t.get("kind") in NEW_KINDS:
                last[t["kind"]] = max(last.get(t["kind"], ""), doc["day"])
    return sorted(NEW_KINDS, key=lambda k: (last.get(k, ""), NEW_KINDS.index(k)))


def game_task(game: Mapping[str, Any]) -> Dict[str, Any]:
    pid, idea = game["puzzle_id"], game["idea"]
    return {"id": f"game:{pid}", "kind": "game", "action": "puzzles", "topic": f"study-{pid}", "count": 1,
            "title": f"A game to study: {idea['title'].lower()} in the {game['opening']}.",
            "text": "Players near your level. Stop at the moment and find the move.",
            "url": f"/study/{pid}?from=today"}


# When the curriculum wants a real game for a stuck idea but none is ready yet.
ANOTHER_WAY_NO_GAME = "This one has been hard. Let's take it slowly, one position at a time."


# A curriculum idea -> the lesson that teaches it from checked positions
# (routes/lessons.py). The day card links there instead of the theme drill
# only when the module's card_ready says this student has positions for it
# (no engine call at card time); otherwise the drill link stays as it was.
LESSON_FOR_IDEA = {
    "theme:defensive_move": "services.defensive_move_lesson",
    "theme:mate_in_one": "services.checks_first_lesson",
}
LESSON_TASK_COUNT = 3
# Done by his answers on the page, never by opening it: the same value and
# meaning as the Develop row's ticks (branch day-card-develop-and-ai-lesson),
# which DayCard and tick() already read.
LESSON_TICKS = "answers"


def theme_drill_url(key: str, count: int = THEME_PUZZLES) -> str:
    return f"/training/theme/theme-{key}?count={count}&from=today"


async def lesson_link(db, user_id: str, pick: Optional[Mapping[str, Any]]) -> Optional[Mapping[str, Any]]:
    """The tactic pick, with {"lesson": ...} added when its idea has a lesson
    and this student has positions for it. Any failure keeps the drill."""
    module = LESSON_FOR_IDEA.get(str((pick or {}).get("id") or ""))
    if not module:
        return pick
    try:
        import importlib

        mod = importlib.import_module(module)
        if await mod.card_ready(db, user_id):
            return {**pick, "lesson": {"url": mod.URL, "topic": mod.TOPIC_KEY}}
    except Exception:                                          # noqa: BLE001
        import logging

        logging.getLogger(__name__).exception("lesson link not checked for %s", user_id)
    return pick


def geometry_on() -> bool:
    """The Board Geometry pages answer (BOARD_GEOMETRY_LEARNING, or DEV_MODE):
    only then may the curriculum offer a geometry lesson."""
    from services.board_geometry_service import feature_enabled

    return feature_enabled()


def geometry_off_ids(ideas: Mapping[str, Any]) -> Tuple[str, ...]:
    """The geometry ideas the picker must skip: all of them while the pages
    are switched off, none otherwise."""
    return () if geometry_on() else tuple(i for i in ideas if str(i).startswith("geometry:"))


def curriculum_geometry_task(pick: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """A geometry lesson (curriculum_map.GEOMETRY_IDEAS) as the NEW row: it
    opens the module's page, and is done by his answers there, which the
    module keeps in coach memory under the row's topic (board_geometry_service
    .record_geometry_answer). None while the pages are switched off."""
    from services import board_geometry_service as bg

    mid = str(pick.get("id") or "").split(":", 1)[-1]
    if not geometry_on():
        return None
    try:
        module = bg.get_module(mid)
    except KeyError:
        return None
    return {"id": f"geometry:{mid}", "kind": "theme", "title": module["title"],
            "text": f"{pick.get('reason_text') or ''} {module.get('summary') or ''}".strip(),
            "action": "lesson", "ticks": LESSON_TICKS, "topic": bg.memory_topic(mid),
            "count": LESSON_TASK_COUNT, "reason_code": pick.get("reason_code"),
            "url": f"/training/geometry/{mid}?from=today"}


def curriculum_theme_task(pick: Mapping[str, Any], rating: Optional[int]) -> Optional[Dict[str, Any]]:
    """The curriculum's tactic idea (services/curriculum_map.next_new) as a day
    task, when Lichess has enough of its puzzles at his level. When the idea
    has a lesson with positions for him (lesson_link), the task opens it."""
    from services.topic_practice_themes import daily_themes, rating_window

    if str(pick.get("id") or "").startswith("geometry:"):
        return curriculum_geometry_task(pick)
    key = str(pick.get("id") or "").split(":", 1)[-1]
    row = daily_themes().get(key)
    lesson = pick.get("lesson") or {}
    if row and lesson.get("url"):
        return {"id": f"theme:{key}", "kind": "theme", "title": row["title"],
                "text": f"{pick['reason_text']} {row['idea']}", "action": "lesson", "ticks": LESSON_TICKS,
                "topic": lesson["topic"], "count": LESSON_TASK_COUNT, "reason_code": pick.get("reason_code"),
                "url": lesson["url"], "drill_url": theme_drill_url(key)}
    low, high = rating_window(rating)
    if not row or supply_in_window(row["theme"], low, high) < MIN_THEME_SUPPLY:
        return None
    return {"id": f"theme:{key}", "kind": "theme", "title": row["title"],
            "text": f"{pick['reason_text']} {row['idea']}", "action": "puzzles",
            "topic": f"theme-{key}", "count": THEME_PUZZLES, "reason_code": pick.get("reason_code"),
            "url": theme_drill_url(key)}


def curriculum_lesson_task(pick: Mapping[str, Any], rating: Optional[int]) -> Optional[Dict[str, Any]]:
    """The curriculum's skill-tree lesson as a day task (same link as before).

    Looked up by skill id with NO rating window (9C phase 2, gap 2 option A,
    signed 17 Dec): the picker already decided the idea is right for him,
    and the window belongs to the old ladder. Before, a pick outside the
    window (a confirmed Philidor at 1895) returned None and the slot fell
    back to the ladder's first lesson (the Ruy Lopez), silently. `rating`
    only chooses the words."""
    sid = str(pick.get("id") or "").split(":", 1)[-1]
    c = lesson_for_skill(sid, rating=rating)
    if c is None:
        return None
    # The lesson's own words already say "at your level": the level reason
    # would only say it twice.
    text = c["text"] if pick.get("reason_code") == "level" else f"{pick['reason_text']} {c['text']}"
    return {**c, "text": text, "reason_code": pick.get("reason_code")}


# How many of his games must reach an opening's line before it displaces a
# lesson the curriculum chose on rating alone. Two, the same bar
# repertoire_refs counts with: one game is a game, not a repertoire.
REPERTOIRE_BEATS_LEVEL = 2
LEVEL_ONLY_REASON = "level"


def _lesson_kind(item_id: Optional[str]) -> Optional[str]:
    """opening / endgame / trap_set for a `lesson:<skill_id>` task id."""
    sid = str(item_id or "").split(":", 1)[-1]
    return (skill_tree().get(sid) or {}).get("kind")


def repertoire_over_level(lesson: Optional[Mapping[str, Any]], pick: Optional[Mapping[str, Any]],
                          rating: Optional[int], done_ids: set,
                          own: Optional[Mapping[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """An opening the curriculum chose on RATING alone gives way to one his
    own games show.

    The ladder's repertoire ranking was reaching nothing on the card: when
    the curriculum has a knowledge pick, pick_new serves that and never asks
    the ladder (measured on S11's real games, 17 Dec -- the ladder answered
    Queen's Gambit with 11 games behind it while the card still showed the
    Ruy, picked with reason_code "level", meaning "a good next idea at your
    level"). Rating is the fallback, so a rating-only reason is exactly the
    one that should yield; a pick made on evidence (missed, focus, objective,
    look back) carries a real reason and is left alone. Only an opening
    displaces an opening -- an endgame he needs is not about his repertoire.
    """
    if not lesson or (pick or {}).get("reason_code") != LEVEL_ONLY_REASON:
        return dict(lesson) if lesson else None
    if _lesson_kind(lesson.get("id")) != "opening":
        return dict(lesson)
    for c in lesson_candidates(rating, done_ids, own):
        if (c.get("fit") == 0 and c.get("reach", 0) >= REPERTOIRE_BEATS_LEVEL
                and _lesson_kind(c.get("id")) == "opening"):
            return {**c, "reason_code": "own_opening"}
    return dict(lesson)


def idea_has_task(idea: str) -> bool:
    """A map idea the day card can open as a task: a theme drill, a First
    Steps class, or a skill-tree lesson (9C phase 2: "a built teaching
    activity exists")."""
    family, _, key = str(idea or "").partition(":")
    if family == "theme":
        from services.topic_practice_themes import daily_themes

        return key in daily_themes()
    if family == "steps":
        return _class(key) is not None
    if family == "skill":
        return lesson_for_skill(key) is not None
    return False


def objective_task(lead: Optional[Mapping[str, Any]], rating: Optional[int],
                   done: Iterable[str] = (), today: Optional[date] = None,
                   history: Sequence[Mapping[str, Any]] = (),
                   closed: Iterable[str] = ()) -> Optional[Dict[str, Any]]:
    """The lead's next step as a day task, for its strand's slot (9C phase 2,
    item 11), or None: no coach's lead, nothing built, or the step is done.

    - checking items: the next one with no vote whose row he has not done,
      "Position n of m";
    - a map idea: its lesson, with the focus reason in the objective's words.
    The task carries `slot` (coaching_objective.STRAND_SLOT)."""
    from services import curriculum_map as cm

    if not lead:
        return None
    act = lead.get("activity") or {}
    # Today's answer gets a step only when his explanation changed how it is
    # taught (coaching_objective._with_lead_method: S11's shape).
    if lead.get("chosen_from") != "coach_lead" and not act.get("method"):
        return None
    title = str(lead.get("title") or "").strip()
    reason = cm.REASONS["focus"].format(objective=cm._lower(title)) if title else ""
    if act.get("method"):
        # The same objective, taught another way because of what he said
        # (coaching_objective.METHOD_REASONS): the card says why.
        from services.coaching_objective import METHOD_REASONS, METHOD_REASONS_READY

        words = METHOD_REASONS_READY if act.get("kind") == "clock_practice" else METHOD_REASONS
        reason = f"{reason} {words.get(act['method'], '')}".strip()
    task = None
    done = set(done)
    if act.get("kind") == "checking_items" and act.get("items"):
        # The next item he has not done yet. An item done on an earlier day
        # that left no vote (opened, or answered with help) stays unvoted,
        # so it is skipped here rather than ending the check: the next one
        # is served until the objective's decide rule moves it.
        ids = [f"objective:{lead['topic_key']}:{i['id']}" for i in act["items"]]
        at = next((k for k, tid in enumerate(ids) if tid not in done), None)
        if at is None:
            return None
        item = act["items"][at]
        of = int(act.get("of") or len(act["items"]))
        n = of - len(act["items"]) + 1 + at
        task = {"id": ids[at], "kind": "check", "action": "open",
                "title": title or "A position to check.", "url": item["url"],
                "text": f"Position {n} of {of}. {reason}".strip(), "reason_code": "objective"}
    elif act.get("kind") == "develop" and act.get("develop") in set(closed):
        # Nothing left there for him (develop_closed). Its reason names that
        # practice, so it is not put on the other one: the week's own
        # Develop row stands instead.
        return None
    elif act.get("kind") == "develop" and act.get("develop") in DEVELOP_KINDS and today is not None:
        # The Develop row, of the kind the objective names; once a week, like
        # the row itself -- except once after a NEWER explanation: what he
        # said must change what he sees, even when this week's row is done
        # (9G-R148 gate, 18 Dec: "I didn't see it" on Wednesday left
        # Thursday's card as it was, because Monday's row was done).
        done_at = develop_done_at_this_week(history, today)
        said_at = _as_aware(act.get("said_at"))
        again = bool(done_at and act.get("method") and said_at and said_at > done_at)
        if done_at and not again:
            return None
        kind = act["develop"]
        spec = DEVELOP_KINDS[kind]
        tid = f"develop:{kind}:{week_days(today)[0].isoformat()}"
        if again:
            # Its own id, so it shows once for this explanation and is not
            # taken for the row already done.
            tid = f"{tid}:said:{said_at.strftime('%Y%m%dT%H%M%S')}"
        task = {"id": tid, "kind": "develop", "develop": kind,
                "action": "open", "ticks": DEVELOP_TICKS, "title": spec["title"],
                "text": f"{reason} {spec['text']}".strip(), "url": spec["url"], "count": spec["count"],
                "reason_code": "objective"}
    elif act.get("kind") == "clock_practice" and act.get("url"):
        # 9H: the clock lead's practice. A run a day; the id carries the day.
        day = (today or date.today()).isoformat()
        task = {"id": f"clock_practice:{day}", "kind": "clock_practice", "develop": CLOCK_DEVELOP,
                "action": "open", "ticks": DEVELOP_TICKS, "count": int(act.get("count") or 1),
                "title": "Practise your clock.",
                "text": f"{reason} Safe moves, played fast, in endings from your own games.".strip(),
                "url": act["url"], "reason_code": "objective"}
    elif act.get("kind") == "lesson" and act.get("idea"):
        idea = str(act["idea"])
        pick = {"id": idea, "reason_code": "focus", "reason_text": reason}
        family = idea.split(":", 1)[0]
        if family == "theme":
            task = curriculum_theme_task(pick, rating)
        elif family == "steps":
            task = curriculum_basics_task(pick)
        elif family == "skill":
            task = curriculum_lesson_task(pick, rating)
    if not task or task.get("id") in done:
        return None
    return {**task, "slot": act.get("slot"), "objective": lead.get("topic_key")}


def done_ids_all(history: Sequence[Mapping[str, Any]]) -> set:
    """Every task id done on an earlier day, whatever its slot."""
    return {t["id"] for doc in history for t in doc.get("tasks") or [] if t.get("done_at") and t.get("id")}


def _class(class_id: str) -> Optional[Dict[str, Any]]:
    from services import first_steps as fs

    return fs.class_by_id(class_id)


def curriculum_basics_task(pick: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The curriculum's First Steps class as a day task. The text is the
    reason, then the class's own rule: the rule is why it is next. A habit's
    practice on real games names its positions (pick["items"])."""
    cid = str(pick.get("id") or "").split(":", 1)[-1]
    cls = _class(cid)
    if not cls:
        return None
    if pick.get("practice"):
        return practice_task(pick, cls)
    title = cls.get("what") or (cls["learnt"][:1].upper() + cls["learnt"][1:])
    return {"id": f"steps:{cid}", "kind": "steps", "action": "class", "class_id": cid, "recall": False,
            "title": title, "text": f"{pick.get('reason_text') or ''} {cls.get('rule') or ''}".strip(),
            "reason_code": pick.get("reason_code"), "url": f"/learn-the-moves?class={cid}"}


def practice_task(pick: Mapping[str, Any], cls: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """A few positions from real games, the day after a habit class was
    passed (curriculum_map._practice, habit_positions.PRACTICE_COUNT)."""
    items = [str(i) for i in pick.get("items") or []]
    if not items:
        return None
    cid = cls["id"]
    name = cls.get("what") or cls["title"]
    # No number in student text (Mohit): "a few", never "three".
    what = "A position from a real game" if len(items) == 1 else "A few positions from real games"
    return {"id": f"practice:steps:{cid}", "of": f"steps:{cid}", "kind": "steps", "action": "class",
            "class_id": cid, "recall": False, "practice": True,
            "title": f"Practise it on real games: {name[:1].lower() + name[1:]}.",
            "text": f"{pick.get('reason_text') or ''} {what}, near your level.".strip(),
            "reason_code": pick.get("reason_code"),
            "url": f"/learn-the-moves?class={cid}&practice=1&items={','.join(items)}"}


# --------------------------------------------------------------------------
# The AI lesson (Milestone 1, Step 3, part D; the builder is part L)
# --------------------------------------------------------------------------
# A lesson the AI built for this student, on verified positions, takes the
# NEW slot ahead of the curriculum map. Read through ONE function the builder
# owns (agreed with smartchesscoach-86, 16 Dec):
#   services.ai_lessons.lesson_for_today(db, user_id, day) -> dict | None
#   {lesson_id, title, text, url, topic_key, finished_at, develop_need?}
# None, or no builder deployed, keeps today's behaviour. The row is done when
# the builder marks the lesson finished; finishing is not understanding (the
# answers' evidence level is kept in coach memory, part M).
AI_LESSON_TICKS = "finished"


async def ai_lesson(db, user_id: str, day: str, tz: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """The student's AI lesson for `day` (his local day), or None. Never
    raises. `tz`: his time zone, so "finished today" is his today; without
    it the builder uses DEFAULT_TZ."""
    try:
        from services.ai_lessons import lesson_for_today
    except ImportError:
        return None
    try:
        lesson = await (lesson_for_today(db, user_id, day, tz=tz) if tz else lesson_for_today(db, user_id, day))
    except Exception:                                          # noqa: BLE001
        logger.exception("ai lesson unread for %s", user_id)
        return None
    return lesson if isinstance(lesson, Mapping) else None


def ai_lesson_task(lesson: Optional[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    """The day card's row for an AI lesson, or None when it lacks what a row
    needs (an id, a page to open, a title)."""
    lesson = lesson or {}
    lid, url, title = lesson.get("lesson_id"), lesson.get("url"), lesson.get("title")
    if not (lid and url and title):
        return None
    return {"id": f"ai_lesson:{lid}", "kind": "ai_lesson", "action": "open", "ticks": AI_LESSON_TICKS,
            "title": str(title), "text": str(lesson.get("text") or ""), "url": str(url),
            "topic_key": lesson.get("topic_key"), "lesson_id": str(lid)}


def pick_new(rating: Optional[int], traps, done_ids: set, order: Sequence[str],
             game: Optional[Mapping[str, Any]] = None, priority: Sequence[str] = (),
             plan: Optional[Mapping[str, Any]] = None,
             own: Optional[Mapping[str, set]] = None) -> Optional[Dict[str, Any]]:
    """One new item, from the first kind in `order` that has one. `plan`: the
    curriculum's picks ({"tactic": ..., "knowledge": ...}); when it has one,
    it decides the theme and the lesson, otherwise the old ladder does.
    `own`: the openings his own games show (own_opening_refs), so the lesson
    ladder offers one he actually plays before one picked by rating.
    A First Steps class ("basics") takes the slot while one is ready: for a
    beginner the ladder has nothing, or nothing he is ready for."""
    plan = plan or {}
    lesson = ai_lesson_task(plan.get("ai_lesson"))
    if lesson and lesson["id"] not in done_ids:
        return lesson
    basics = curriculum_basics_task(plan["basics"]) if plan.get("basics") else None
    if basics:
        return basics
    tactic = plan.get("tactic") or {}
    if tactic.get("medium") == "game":
        # Stuck on this idea: the curriculum asks for a real game instead of
        # more puzzles (curriculum_map._continue). Only say so when there is
        # one: the teaching game prepared for this same idea.
        key = str(tactic.get("id") or "").split(":", 1)[-1]
        if game and (game.get("idea") or {}).get("key") == key and f"game:{game['puzzle_id']}" not in done_ids:
            return {**game_task(game), "text": f"{tactic['reason_text']} {game_task(game)['text']}",
                    "reason_code": "another_way"}
        tactic = {**tactic, "reason_text": ANOTHER_WAY_NO_GAME}
        plan = {**plan, "tactic": tactic}
    theme = curriculum_theme_task(plan["tactic"], rating) if plan.get("tactic") else None
    lesson = curriculum_lesson_task(plan["knowledge"], rating) if plan.get("knowledge") else None
    # A rating-only opening pick yields to one his own games show.
    lesson = repertoire_over_level(lesson, plan.get("knowledge"), rating, done_ids, own)
    pools = {
        "game": [game_task(game)] if game and f"game:{game['puzzle_id']}" not in done_ids else [],
        "theme": [theme] if theme else theme_candidates(rating, done_ids, priority),
        "trap": trap_candidates(traps, done_ids),
        "lesson": [lesson] if lesson else lesson_candidates(rating, done_ids, own),
    }
    for kind in order:
        if pools.get(kind):
            return pools[kind][0]
    return None


# --------------------------------------------------------------------------
# The other tasks
# --------------------------------------------------------------------------
# --------------------------------------------------------------------------
# The FIX row reads yesterday's answer (Mohit, correction 2: a right answer,
# a wrong one and one that took help lead to different next steps).
# --------------------------------------------------------------------------
# The answer codes coach memory keeps on a FIX answer (answer_memory).
FIX_WRONG, FIX_HELPED, FIX_ALONE = "wrong", "right_with_help", "right_alone"
# right_unmeasured counts as helped there, so it does here.
FIX_HELP_CODES = ("right_with_help", "right_unmeasured")
FIX_AFTER_WRONG, FIX_AFTER_HELP, FIX_AFTER_ALONE = "fix_after_wrong", "fix_after_help", "fix_after_alone"
# A plan step -> (the curriculum idea whose lesson teaches it, the word for
# it on the card). The lesson comes from LESSON_FOR_IDEA when this student
# has positions for it (lesson_link); otherwise the step's own learn page.
STEP_IDEA = {
    "habit:gap:missed_tactic:missed_mate": ("theme:mate_in_one", "mate"),
    "habit:gap:missed_tactic:missed_fork": ("theme:fork", "fork"),
    "habit:gap:missed_tactic:missed_pin": ("theme:pin", "pin"),
    "habit:gap:missed_tactic:missed_skewer": ("theme:skewer", "skewer"),
    "habit:gap:piece_safety:destination_safety_exact": (None, "safe square"),
    "habit:gap:king_safety:ignored_king_attack": (None, "attack on your king"),
    "habit:knowledge:development": (None, "opening move"),
}
FIX_WORDS = {
    FIX_AFTER_WRONG: ("First the idea, then one from your games.",
                      "Last time's {idea} got away from you. Let's go over the idea first, "
                      "then find another one in your own games."),
    "wrong_no_fresh": ("Let's go over this idea again.",
                       "Last time's {idea} got away from you. Let's go over the idea again."),
    FIX_AFTER_HELP: ("Find the better move in one of your games, on your own.",
                     "Last time's {idea} took a hint. Here is another one from your games, on your own."),
    "help_no_fresh": ("Practise this idea on your own.",
                      "Last time's {idea} took a hint. Here are some more, on your own."),
    FIX_AFTER_ALONE: (None,
                      "You found last time's {idea} on your own. Here is the next one. "
                      "We will come back to it in a few days."),
    # No position of the idea he has never been shown is left: one he has
    # seen, said as a retry (coordinator, 17 Dec). Its answer counts as with
    # help (answer_memory.find_answered: the row's "retry").
    "wrong_retry": ("First the idea, then one you have seen before.",
                    "Last time's {idea} got away from you. Let's go over the idea first, "
                    "then try {when} again, now that you know the idea."),
    "help_retry": ("Try one you have seen before, on your own.",
                   "Last time's {idea} took a hint. Try {when} again, on your own."),
    # Right alone moves ON to another idea (coordinator, 17 Dec: the three
    # answers give three different next positions, not only three wordings).
    "alone_next_idea": (None,
                        "You found last time's {idea} on your own, so we move on to the next idea. "
                        "We will come back to the {idea} in a few days."),
}


def step_word(step_key: Any) -> str:
    return (STEP_IDEA.get(str(step_key or "")) or (None, "position"))[1]


def _find_task(step: Mapping[str, Any], item: Mapping[str, Any]) -> Dict[str, Any]:
    topic = step.get("title") or ""
    return {"id": f"fix:find:{item['ref']}", "kind": "fix", "action": "open",
            "title": "Find the better move in one of your games.",
            "text": f"This week's step: {topic[:1].lower() + topic[1:]}.",
            "url": item.get("url"), "step_key": step.get("key"), "plan_action": "find",
            "ref": item.get("ref")}


def last_fix_answer(history: Sequence[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    """The most recent FIX "find" row he answered, with the answer coach
    memory kept for it (fix_answers put it on the row), or None."""
    for doc in sorted(history, key=lambda d: d.get("day") or "", reverse=True):
        rows = [t for t in doc.get("tasks") or [] if find_puzzle_id(t) and t.get("done_at")]
        if rows:
            t = rows[-1]
            if not t.get("answer"):
                return None
            return {"step_key": t.get("step_key"), "ref": t.get("ref"), "answer": t["answer"],
                    "day": doc.get("day"), "lesson": t.get("next_lesson"), "seen": seen_positions(history)}
    return None


def seen_positions(history: Sequence[Mapping[str, Any]]) -> Dict[str, str]:
    """ref -> the first day a position of his games was on his card, as a FIX
    "find" row or its look back. A position he has seen is never "fresh"
    (coordinator, 17 Dec: S11's day-3 "fresh" mate was his day-1 FIX row)."""
    seen: Dict[str, str] = {}
    for doc in history:
        day = str(doc.get("day") or "")
        for t in doc.get("tasks") or []:
            tid = str(t.get("id") or "")
            of = str(t.get("of") or "")
            ref = (t.get("ref") if tid.startswith("fix:find:") else
                   of[len("fix:find:"):] if of.startswith("fix:find:") else None)
            if ref and (ref not in seen or day < seen[ref]):
                seen[ref] = day
    return seen


def _fresh_or_retry(step: Mapping[str, Any], done: Mapping[str, Any], last: Mapping[str, Any]
                    ) -> Tuple[Optional[Mapping[str, Any]], Optional[str]]:
    """A position of this step's idea for the row after a wrong or helped
    answer: (item, None) for one he has never been shown; else (item, "when")
    for a retry of one he has seen, the one he just answered last; (None,
    None) when the step has no position at all."""
    items = [i for i in (step.get("work") or {}).get("find") or [] if i.get("ref")]
    seen = dict(last.get("seen") or {})
    tried = set((done.get(step.get("key")) or {}).get("find") or []) | {last.get("ref")} | set(seen)
    fresh = next((i for i in items if i["ref"] not in tried), None)
    if fresh:
        return fresh, None
    again = (next((i for i in items if i["ref"] != last.get("ref")), None)
             or next((i for i in items if i["ref"] == last.get("ref")), None))
    if not again:
        return None, None
    return again, _when_seen(seen.get(again["ref"]) or last.get("day"), last.get("day"))


def _when_seen(seen_day: Optional[str], answer_day: Optional[str]) -> str:
    """'the one from Monday' within the week before his answer, else 'one you
    have seen before'. Words, no dates."""
    try:
        seen_d, ans_d = date.fromisoformat(str(seen_day)), date.fromisoformat(str(answer_day))
    except (TypeError, ValueError):
        return "one you have seen before"
    if 0 <= (ans_d - seen_d).days < 7:
        return f"the one from {seen_d.strftime('%A')}"
    return "one you have seen before"


async def with_fix_lesson(db, user_id: str, history: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """After a wrong FIX answer, the idea's lesson (LESSON_FOR_IDEA via
    lesson_link, when he has positions for it), put on that row as
    "next_lesson" for pick_fix. Otherwise the history as it was."""
    last = last_fix_answer(history)
    if not last or last.get("answer") != FIX_WRONG:
        return history
    idea = (STEP_IDEA.get(str(last.get("step_key") or "")) or (None, ""))[0]
    lesson = ((await lesson_link(db, user_id, {"id": idea})) or {}).get("lesson") if idea else None
    if not lesson:
        return history
    out = []
    for doc in history:
        if doc.get("day") == last["day"]:
            doc = {**doc, "tasks": [({**t, "next_lesson": lesson} if t.get("ref") == last["ref"]
                                     and find_puzzle_id(t) else t) for t in doc.get("tasks") or []]}
        out.append(doc)
    return out


def _after_answer(steps: Sequence[Mapping[str, Any]], done: Mapping[str, Any],
                  last: Mapping[str, Any], lesson: Optional[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    """The next FIX row after a wrong or helped answer: the same idea, a
    position from his games he has not had (never the same one again)."""
    code = last.get("answer")
    if code != FIX_WRONG and code not in FIX_HELP_CODES:
        return None
    step = next((s for s in steps if s.get("key") and s.get("key") == last.get("step_key")), None)
    if not step:
        return None
    work = step.get("work") or {}
    fresh, when = _fresh_or_retry(step, done, last)
    idea = step_word(step["key"])
    after = {"ref": last.get("ref"), "answer": code, "day": last.get("day")}
    retry = {"retry": True} if when else {}
    if code == FIX_WRONG:
        learn = (lesson or {}).get("url") or (work.get("learn") or {}).get("url") or "/learn"
        key = "wrong_retry" if when else FIX_AFTER_WRONG if fresh else "wrong_no_fresh"
        base = {**_find_task(step, fresh), **retry} if fresh else {
            "id": f"fix:learn:{step['key']}:{last.get('ref')}", "kind": "fix", "action": "open",
            "url": learn, "step_key": step["key"], "plan_action": "learn"}
        title, text = FIX_WORDS[key]
        return {**base, "title": title, "text": text.format(idea=idea, when=when),
                "lesson": {"url": learn, **({"topic": lesson["topic"]} if (lesson or {}).get("topic") else {})},
                "reason_code": FIX_AFTER_WRONG, "after": after}
    key = "help_retry" if when else FIX_AFTER_HELP if fresh else "help_no_fresh"
    base = {**_find_task(step, fresh), **retry} if fresh else {
        "id": f"fix:alone:{step['key']}:{last.get('ref')}", "kind": "fix", "action": "open",
        "url": step.get("practice_url") or (work.get("learn") or {}).get("url") or "/learn",
        "step_key": step["key"], "plan_action": "practise"}
    title, text = FIX_WORDS[key]
    return {**base, "title": title, "text": text.format(idea=idea, when=when),
            "reason_code": FIX_AFTER_HELP, "after": after}


def pick_fix(file: Mapping[str, Any], week_done: Mapping[str, Any],
             last: Optional[Mapping[str, Any]] = None,
             lesson: Optional[Mapping[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """The next undone piece of this week's plan work, else the last game.

    `last`: his last FIX answer (last_fix_answer). Wrong: the idea's lesson,
    then a fresh position of the same idea. Helped: a fresh position, on his
    own. Alone: the next item, as before, and a look back later
    (pick_look_back). `lesson`: the idea's lesson link (lesson_link)."""
    done = (week_done or {}).get("done") or {}
    steps = list((file.get("plan") or {}).get("steps") or [])
    if last:
        after = _after_answer(steps, done, last, lesson or last.get("lesson"))
        if after:
            return after
    row = None
    for step in steps:
        work = step.get("work") or {}
        step_done = done.get(step.get("key")) or {}
        topic = step.get("title") or ""
        for item in work.get("find") or []:
            if item.get("ref") not in (step_done.get("find") or []):
                row = _find_task(step, item)
                break
        if row:
            break
        for item in work.get("play") or []:
            if item.get("ref") not in (step_done.get("play") or []):
                return {"id": f"fix:play:{item['ref']}", "kind": "fix", "action": "play_position",
                        "title": "Play a position from your games.",
                        "text": f"Practise it with your coach until the better move comes easily. This week's step: "
                                f"{topic[:1].lower() + topic[1:]}.",
                        "position": {k: item.get(k) for k in ("fen", "user_color", "source_game_id")},
                        "step_key": step.get("key"), "plan_action": "play", "ref": item.get("ref")}
    if last and last.get("answer") == FIX_ALONE:
        moved = _next_idea_row(steps, done, last.get("step_key"), last.get("seen"))
        row = moved or row
        if row:
            words = FIX_WORDS["alone_next_idea" if moved else FIX_AFTER_ALONE][1]
            return {**row, "text": words.format(idea=step_word(last.get("step_key"))),
                    "reason_code": FIX_AFTER_ALONE,
                    "after": {"ref": last.get("ref"), "answer": FIX_ALONE, "day": last.get("day")}}
    if row:
        return row
    last_game = file.get("last_game") or {}
    if last_game.get("review_url") and not last_game.get("clean"):
        return {"id": f"fix:last:{last_game.get('game_id')}", "kind": "fix", "action": "open",
                "title": "Look at your last game at the move that decided it.",
                "text": "Find the better move before you look at the answer.", "url": last_game["review_url"]}
    return None


def _next_idea_row(steps: Sequence[Mapping[str, Any]], done: Mapping[str, Any],
                   step_key: Any, seen: Optional[Mapping[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """After a right-alone answer: the first undone position of ANOTHER step
    (another idea), the steps after his in order, then the ones before. None
    when no other step has one left: then the same step's next item."""
    keys = [s.get("key") for s in steps]
    if not step_key or step_key not in keys:
        return None
    at = keys.index(step_key)
    others = [s for s in list(steps[at + 1:]) + list(steps[:at]) if s.get("key") != step_key]
    # One he has never been shown first, in any other step; else this week's
    # next undone one, as before.
    for skip in (set(seen or {}), set()):
        for step in others:
            tried = set((done.get(step.get("key")) or {}).get("find") or []) | skip
            item = next((i for i in (step.get("work") or {}).get("find") or []
                         if i.get("ref") and i["ref"] not in tried), None)
            if item:
                return _find_task(step, item)
    return None


def lead_after_answer(lead_task: Optional[Mapping[str, Any]], file: Mapping[str, Any],
                      week_done: Mapping[str, Any], last: Optional[Mapping[str, Any]]
                      ) -> Optional[Dict[str, Any]]:
    """A Repair lead that takes the FIX slot keeps the answer rule
    (coordinator, 17 Dec), when his last FIX answer was on the lead's own idea:
      wrong   the lead's lesson, then a fresh position of the idea from his games;
      helped  a fresh position of the idea, on his own, no lesson;
      alone   the lead's own step, as built (he moves on), and a look back later.
    Each keeps the lead's slot and objective, with reason_code and after.
    Otherwise (no answer, another slot, a checking-items lead, an answer on
    another idea) the lead's row as it was."""
    if not lead_task or lead_task.get("slot") != "fix" or not last:
        return dict(lead_task) if lead_task else lead_task
    idea = str(lead_task.get("id") or "")
    answered = (STEP_IDEA.get(str(last.get("step_key") or "")) or (None, ""))[0]
    if lead_task.get("kind") == "check" or not idea.startswith("theme:") or idea != answered:
        return dict(lead_task)
    code = last.get("answer")
    word = step_word(last.get("step_key"))
    after = {"ref": last.get("ref"), "answer": code, "day": last.get("day")}
    keep = {k: lead_task[k] for k in ("slot", "objective", "lead") if k in lead_task}
    if code == FIX_ALONE:
        return {**lead_task, "text": FIX_WORDS[FIX_AFTER_ALONE][1].format(idea=word),
                "reason_code": FIX_AFTER_ALONE, "after": after}
    if code != FIX_WRONG and code not in FIX_HELP_CODES:
        return dict(lead_task)
    steps = list((file.get("plan") or {}).get("steps") or [])
    done = (week_done or {}).get("done") or {}
    step = next((s for s in steps if s.get("key") == last.get("step_key")), None)
    fresh, when = _fresh_or_retry(step, done, last) if step else (None, None)
    retry = {"retry": True} if when else {}
    if code == FIX_WRONG:
        lesson = ({"url": lead_task["url"], **({"topic": lead_task["topic"]} if lead_task.get("topic") else {})}
                  if lead_task.get("action") == "lesson" and lead_task.get("url")
                  else dict(last.get("lesson") or {}) or {"url": lead_task.get("url") or "/learn"})
        title, text = FIX_WORDS["wrong_retry" if when else FIX_AFTER_WRONG if fresh else "wrong_no_fresh"]
        base = {**_find_task(step, fresh), **retry} if fresh else dict(lead_task)
        return {**base, **keep, "title": title, "text": text.format(idea=word, when=when), "lesson": lesson,
                "reason_code": FIX_AFTER_WRONG, "after": after}
    title, text = FIX_WORDS["help_retry" if when else FIX_AFTER_HELP if fresh else "help_no_fresh"]
    base = ({**_find_task(step, fresh), **retry} if fresh
            else {**lead_task, "url": lead_task.get("drill_url") or lead_task.get("url")})
    return {**base, **keep, "title": title, "text": text.format(idea=word, when=when),
            "reason_code": FIX_AFTER_HELP, "after": after}


async def fix_answers(db, user_id: str, history: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """The history with each answered FIX "find" row carrying the code coach
    memory kept for its LATEST answer ("answer"). One indexed read of the
    step topics (coaching_topics user_id + topic_key). Any failure: no codes,
    so the FIX row is picked as before.

    Latest, not first (R148 gate run 2): S11 missed the fork on D3, retried
    the same position on D4 and found it, and D5 and D6 still said "Last
    time's fork got away from you", because the D3 answer was read for both
    rows. Events are kept in the order they were written, so with no time
    on one of them the later one in the list wins."""
    try:
        from services import answer_memory as am
        from services import coaching_relationship as cr

        wanted: Dict[str, str] = {}
        for doc in history:
            for t in doc.get("tasks") or []:
                pid = find_puzzle_id(t) if t.get("done_at") else None
                topic = am.plan_step_topic(t.get("step_key")) if pid else ""
                if topic:
                    wanted[pid] = topic
        if not wanted:
            return list(history)
        docs = await db[cr.COLLECTION].find({"user_id": user_id, "topic_key": {"$in": sorted(set(wanted.values()))}},
                                            {"_id": 0, "topic_key": 1, "events": 1}).to_list(None)
        latest: Dict[str, Tuple[Any, str]] = {}
        for d in docs:
            for ev in d.get("events") or []:
                pid = str((ev.get("ref") or {}).get("id") or "")
                code = ev.get("answer")
                if ev.get("surface") != am.FIND_SURFACE or pid not in wanted or code not in am.ANSWER_CODES:
                    continue
                when = ev.get("at")
                kept = latest.get(pid)
                if kept is None or when is None or kept[0] is None or when >= kept[0]:
                    latest[pid] = (when, code)
        out = []
        for doc in history:
            tasks = [({**t, "answer": latest[find_puzzle_id(t)][1]}
                      if t.get("done_at") and find_puzzle_id(t) in latest else t) for t in doc.get("tasks") or []]
            out.append({**doc, "tasks": tasks})
        return out
    except Exception:                                          # noqa: BLE001
        logger.exception("fix answers not read for %s", user_id)
        return list(history)


def look_back_days(history: Sequence[Mapping[str, Any]]) -> Dict[str, List[date]]:
    """idea id -> the days its look backs were done."""
    out: Dict[str, List[date]] = {}
    for doc in history:
        for t in doc.get("tasks") or []:
            if t.get("slot") == "look_back" and t.get("done_at") and t.get("of"):
                out.setdefault(t["of"], []).append(date.fromisoformat(doc["day"]))
    return out


def curriculum_look_back(due: Mapping[str, Any], today: date) -> Optional[Dict[str, Any]]:
    """The curriculum's look back (curriculum_map.due_look_back) as a day task:
    one position he has never tried, on an idea he practised before."""
    from services.topic_practice_themes import daily_themes

    if str(due.get("id") or "").startswith("steps:"):
        return basics_look_back(due, today)
    key = str(due.get("id") or "").split(":", 1)[-1]
    if key not in daily_themes():
        return None
    title = due["title"][:1].lower() + due["title"][1:]
    if due.get("reason_code") == "slipped":
        text = "This one slipped last time. A new position, to see where it stands."
    else:
        first = due.get("first_practised")
        # A weekday name is only clear inside the last week.
        when = (f"on {first.strftime('%A')}" if first and (today - first.date()).days <= 6
                else "more than a week ago")
        text = f"You worked on this {when}. A position you have not seen, to show it stuck."
    return {"id": f"look:theme:{key}:{today.isoformat()}", "of": f"theme:{key}", "kind": "theme",
            "action": "puzzles", "title": f"Look back: {title}.", "text": text,
            "topic": f"theme-{key}", "count": 1, "reason_code": due.get("reason_code"),
            "url": f"/training/theme/theme-{key}?count=1&from=today"}


async def _habit_positions(db, user_id: str, cid: str, level: int, today_: date, count: int,
                           also_seen: Iterable[str] = ()) -> List[str]:
    """For a thinking habit: positions from real games he has not seen in a
    look back or a practice (services/habit_positions.py). One indexed read
    of his own sessions; the pick itself is from a file, with no board work.
    Seeded by the day, so the card names the same positions all day."""
    import random

    from services import first_steps as fs
    from services import habit_positions as hp

    if cid not in hp.POOLS_FOR_CLASS:
        return []
    rows = await db[fs.SESSIONS].find(
        {"user_id": user_id, "self_serve": True, "kind": {"$in": ["recall", "practice"]}, "class_id": cid},
        {"_id": 0, "items.item_id": 1}).limit(200).to_list(None)
    seen = [r.get("item_id") for s in rows for r in s.get("items") or []] + list(also_seen)
    picked = hp.pick_many(cid, level, seen, count, rng=random.Random(f"{user_id}:{cid}:{today_.isoformat()}"))
    return [p["id"] for p in picked]


async def _habit_position(db, user_id: str, cid: str, level: int, today_: date,
                          also_seen: Iterable[str] = ()) -> Dict[str, Any]:
    """The look back's one position (see _habit_positions). `also_seen`:
    today's practice positions, so the two never show the same one."""
    picked = await _habit_positions(db, user_id, cid, level, today_, 1, also_seen)
    return {"item": picked[0]} if picked else {}


def basics_look_back(due: Mapping[str, Any], today: date) -> Optional[Dict[str, Any]]:
    """A look back at a First Steps class. A thinking habit gets a position
    from a real game he has not seen (due["item"]); any other class has its
    one recall item, and its second look back shows the same item, so those
    words never say it is unseen."""
    cid = str(due.get("id") or "").split(":", 1)[-1]
    cls = _class(cid)
    if not cls or not cls.get("recall"):
        return None
    name = cls.get("what") or cls["title"]
    fresh = bool(due.get("item"))
    one = "A new position from a real game" if fresh else "A position"
    if due.get("reason_code") == "slipped":
        text = f"This one slipped last time. {one}, to see where it stands."
    else:
        first = due.get("first_practised")
        when = (f"on {first.strftime('%A')}" if first and (today - first.date()).days <= 6
                else "more than a week ago")
        text = f"You learned this {when}. {one}, to show it stuck."
    url = f"/learn-the-moves?class={cid}&recall=1" + (f"&item={due['item']}" if fresh else "")
    return {"id": f"look:steps:{cid}:{today.isoformat()}", "of": f"steps:{cid}", "kind": "steps",
            "action": "class", "class_id": cid, "recall": True,
            "title": f"Look back: {name[:1].lower() + name[1:]}.", "text": text,
            "reason_code": due.get("reason_code"), "url": url}


def pick_look_back(history: Sequence[Mapping[str, Any]], today: date,
                   due: Optional[Mapping[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """The most overdue idea learned LOOK_BACK_DAYS ago that has not had that
    look back yet. `history`: earlier day documents, any order.

    `due`: the curriculum's pick for tactic ideas (curriculum_map.due_look_back).
    When the curriculum is in use it owns themes, because a finished day task
    ("six attempts, right or wrong") is not learning; this history rule is
    then kept only for traps."""
    if due:
        task = curriculum_look_back(due, today)
        if task:
            return task
    curriculum_owns_themes = due is not None
    learned: Dict[str, Tuple[date, Mapping[str, Any]]] = {}
    looks: Dict[str, int] = {}
    for doc in history:
        d = date.fromisoformat(doc["day"])
        for t in doc.get("tasks") or []:
            if not t.get("done_at"):
                continue
            if curriculum_owns_themes and t.get("kind") == "theme":
                continue
            if t.get("slot") == "new" and t.get("kind") in ("theme", "trap"):
                learned.setdefault(t["id"], (d, t))
            elif t.get("slot") == "fix" and t.get("answer") == FIX_ALONE and find_puzzle_id(t):
                # Found on his own: the same position comes back later, the
                # look back that shows it stuck (correction 2, 17 Dec).
                learned.setdefault(t["id"], (d, t))
            elif t.get("slot") == "look_back":
                looks[t.get("of")] = looks.get(t.get("of"), 0) + 1
    due = []
    for item_id, (d, t) in learned.items():
        n = looks.get(item_id, 0)
        if n < len(LOOK_BACK_DAYS) and (today - d).days >= LOOK_BACK_DAYS[n]:
            due.append(((today - d).days - LOOK_BACK_DAYS[n], d, t))
    if not due:
        return None
    _, d, t = max(due, key=lambda x: x[0])
    when = d.strftime("%A")
    if t["kind"] == "fix":
        url = str(t.get("url") or "")
        url += "" if "find=1" in url else ("&" if "?" in url else "?") + "find=1"
        return {"id": f"look:{t['id']}:{today.isoformat()}", "of": t["id"], "kind": "fix", "action": "open",
                "title": "Look back: a move you found in one of your games.",
                "text": f"You found it on {when}, on your own. Find it again before you look.",
                "url": url, "reason_code": FIX_AFTER_ALONE}
    if t["kind"] == "theme":
        return {"id": f"look:{t['id']}:{today.isoformat()}", "of": t["id"], "kind": "theme", "action": "puzzles",
                "title": f"Look back: {t['title'].lower()}.",
                "text": f"You learned this on {when}. A puzzle to show it stuck.",
                "topic": t["topic"], "count": 1, "url": f"/training/theme/{t['topic']}?count=1&from=today"}
    url = t.get("practice_url") or t.get("url")
    return {"id": f"look:{t['id']}:{today.isoformat()}", "of": t["id"], "kind": "trap", "action": "open",
            "title": f"Look back: {t['title'][:1].lower() + t['title'][1:]}.",
            "text": f"You learned it on {when}. Practise it with your coach.", "url": url}


# A game with the coach is practice WITH help (the coach guides it), never "a
# real game": independent use is the student's next rated games (Milestone 1,
# Step 3). The words say so.
APPLY_TITLE = "A practice game with your coach."
APPLY_TEXT = "Use what you worked on today. Your next rated games show if it stuck."


def pick_play(file: Mapping[str, Any], new: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    advice = file.get("clock_advice") or {}
    if advice.get("instead"):
        clock = advice["instead"]
        return {"id": f"play:clock:{clock}", "kind": "clock", "action": "games", "clock": clock,
                "count": CLOCK_GAMES, "title": f"A few games at {clock}.",
                "text": f"Your {clock} games go better than your {', '.join(advice.get('clocks') or [])} games."}
    if new and new.get("kind") == "trap" and new.get("practice_url"):
        return {"id": f"play:{new['id']}", "kind": "play", "action": "open", "url": new["practice_url"],
                "title": "Practise today's trap with your coach.", "text": "Set it up and see it work on the board."}
    return {"id": "play:coach", "kind": "play", "action": "open", "url": "/play-with-coach",
            "title": APPLY_TITLE, "text": APPLY_TEXT}


# After the rules classes, for a student who has never finished a game here:
# the day's step is that first game (coordinator, 14 Dec).
FIRST_GAME = {"id": "play:first", "kind": "play", "action": "open", "url": "/play-with-coach",
              "title": "Play your first game.",
              "text": "You know how the pieces move now. Try it in a practice game with your coach."}


def practice_offered(history: Sequence[Mapping[str, Any]]) -> set:
    """Habit ideas whose practice on real games an earlier day offered, done
    or not: it is offered once, and skipping it never holds up the next class."""
    return {t.get("of") for doc in history for t in doc.get("tasks") or [] if t.get("practice")}


def done_new_ids(history: Sequence[Mapping[str, Any]]) -> set:
    return {t["id"] for doc in history for t in doc.get("tasks") or [] if t.get("slot") == "new" and t.get("done_at")}


# --------------------------------------------------------------------------
# Develop: calculation and looking ahead (Milestone 1, Step 3, part D)
# --------------------------------------------------------------------------
# Once a week, the skills no puzzle answer shows: seeing a line through
# without moving the pieces, and seeing what the opponent will play. Both
# pages exist and store every answer (calculation_test_attempts,
# diagnostic_probe_attempts); nothing linked to them (FOUNDATION/m2/A3).
# The row is done by answers, never by opening the page.
# The probe bank's row whose every question asks for the opponent's move
# (data/probe_items.json: 60 opponent_reply items, row CG-15-06). With no row
# the page serves the row it knows least about, and only 1 of 5 questions
# matched "What will they play?" on S11's day 3 (coordinator, 17 Dec).
DEVELOP_PROBE_ROW = "CG-15-06"
DEVELOP_KINDS = {
    "calculation": {"url": "/calculation-test", "count": 3,
                    "title": "Work out a line in your head.",
                    "text": "A few positions from your own games. Write the moves you would play, without moving the pieces."},
    # The row pin stays (HEAD): without ?row= the page serves the row it knows
    # least about, which is the S11 day-3 bug named in the comment above.
    # develop-row-147 dropped it, which was not part of taking the numbers out.
    "probe": {"url": f"/probe?row={DEVELOP_PROBE_ROW}", "count": 5,
              "title": "What will they play?",
              "text": "A few positions. Your move is already played. Say what your opponent will play next."},
}
# What each Develop kind's questions must be: the row's title promises it.
DEVELOP_TASKS = {"probe": "opponent_reply"}
DEVELOP_TICKS = "answers"
# The develop kind of the clock lead's row (9H clock practice): ticked by
# his clock tries today (develop_answers), never by opening it.
CLOCK_DEVELOP = "clock_practice"
# Which kind leads is decided by evidence, in this order (coordinator, 16 Dec:
# adapt by evidence; rating only when there is none):
#   lesson    the AI lesson for him names a Develop need (lesson_for_today)
#   pressure  his own games: more mistakes when in check or a piece is
#             attacked than in calm positions (develop_lead_from_games)
#   games     his games are read and show no such gap: calculation
#   level     no game read and no lesson: his level, as a fallback only
DEVELOP_LEAD_WORDS = {
    "pressure": "In your games, more mistakes come when a piece is attacked or you are in check.",
}
# The level fallback: under it, looking one move ahead (probe) before
# writing whole lines (calculation). A STARTING PICK, not a measured number.
DEVELOP_PROBE_FIRST_BELOW = 1000
# His own recent games for the pressure read: 20, because 10 games hold too
# few attacked positions for the gap test to say anything.
DEVELOP_GAMES = 20
# A mistake for this read: the move lost at least a pawn. Step 1 (1B) used the
# game ledger's tiers on 40 games, so its counts differ from this read.
DEVELOP_MISTAKE_CP = 100
# The gap must clear a two-proportion test at 95% (z > 1.96), as Step 1's
# headline rule did, and each side needs this many moves to be tested at all.
DEVELOP_MIN_MOVES = 40


def develop_done_this_week(history: Sequence[Mapping[str, Any]], today: date) -> bool:
    week = {d.isoformat() for d in week_days(today)}
    # A clock practice run (the clock lead's row) is not the week's Develop.
    return any(t.get("slot") == "develop" and t.get("done_at") and t.get("develop") != CLOCK_DEVELOP
               for doc in history if doc.get("day") in week for t in doc.get("tasks") or [])


def _as_aware(value: Any) -> Optional[datetime]:
    """A stored time as an aware UTC datetime (Mongo gives naive UTC; a
    string is ISO), or None."""
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    if not isinstance(value, datetime):
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def develop_done_at_this_week(history: Sequence[Mapping[str, Any]], today: date) -> Optional[datetime]:
    """When this week's newest Develop row was done, or None. A row marked
    done with no readable time counts as done at the start of the week."""
    week = {d.isoformat() for d in week_days(today)}
    newest: Optional[datetime] = None
    for doc in history:
        if doc.get("day") not in week:
            continue
        for t in doc.get("tasks") or []:
            # A clock practice run (the clock lead's row) is not the week's Develop.
            if t.get("slot") != "develop" or not t.get("done_at") or t.get("develop") == CLOCK_DEVELOP:
                continue
            at = _as_aware(t.get("done_at")) or datetime.combine(week_days(today)[0], datetime.min.time(),
                                                                tzinfo=timezone.utc)
            newest = at if newest is None or at > newest else newest
    return newest


def pick_develop(history: Sequence[Mapping[str, Any]], today: date, level: Optional[int],
                 stage: Optional[str] = None, lead: Optional[Tuple[str, str]] = None,
                 closed: Iterable[str] = ()) -> Optional[Dict[str, Any]]:
    """The week's Develop row, or None when one is already done this week
    (Monday to Sunday of his own day) or he is still learning the rules.

    `lead`: (kind, why) from his evidence (develop_lead); None means no
    evidence, and his level picks. The lead goes first; after that the two
    kinds take turns week by week, the one done longest ago first. Same id
    all week, so a row not done on Monday is the same row on Tuesday.
    `closed`: the kinds whose page has no whole visit left for him
    (develop_closed); the other kind takes the row, and with both closed
    there is no row."""
    if stage in ("rules", "first_game") or develop_done_this_week(history, today):
        return None
    last: Dict[str, str] = {}
    for doc in history:
        for t in doc.get("tasks") or []:
            if t.get("slot") == "develop" and t.get("done_at") and t.get("develop") in DEVELOP_KINDS:
                last[t["develop"]] = max(last.get(t["develop"], ""), str(doc.get("day") or ""))
    if lead and lead[0] in DEVELOP_KINDS:
        first_kind, why = lead
    else:
        first_kind, why = ("probe" if (level or 0) < DEVELOP_PROBE_FIRST_BELOW else "calculation"), "level"
    order = (first_kind, "calculation" if first_kind == "probe" else "probe")
    open_kinds = [k for k in order if k not in set(closed)]
    if not open_kinds:
        return None
    kind = sorted(open_kinds, key=lambda k: (last.get(k, ""), order.index(k)))[0]
    spec = DEVELOP_KINDS[kind]
    monday = week_days(today)[0].isoformat()
    text = spec["text"]
    if kind == first_kind and DEVELOP_LEAD_WORDS.get(why):
        text = f"{DEVELOP_LEAD_WORDS[why]} {text}"
    return {"id": f"develop:{kind}:{monday}", "kind": "develop", "develop": kind, "action": "open",
            "ticks": DEVELOP_TICKS, "title": spec["title"], "text": text,
            "url": spec["url"], "count": spec["count"], "reason_code": why if kind == first_kind else "turns"}


def under_pressure(fen: Any) -> bool:
    """Before his move: he is in check, or one of his pieces (not the king) is
    attacked by a cheaper piece, or attacked and not protected. The same
    board fact Step 1 (1B) counted."""
    import chess

    from services.caption_facts import PIECE_VALUE_CP

    try:
        board = chess.Board(str(fen))
    except (ValueError, TypeError):
        return False
    if board.is_check():
        return True
    me = board.turn
    for sq, piece in board.piece_map().items():
        if piece.color != me or piece.piece_type == chess.KING:
            continue
        attackers = board.attackers(not me, sq)
        if not attackers:
            continue
        cheapest = min(PIECE_VALUE_CP.get(board.piece_at(a).piece_type, 0) for a in attackers)
        if cheapest < PIECE_VALUE_CP.get(piece.piece_type, 0) or not board.attackers(me, sq):
            return True
    return False


def pressure_counts(games: Sequence[Mapping[str, Any]], rows: Sequence[Mapping[str, Any]]
                    ) -> Tuple[int, int, int, int]:
    """(mistakes under pressure, moves under pressure, mistakes calm, moves
    calm): his own moves, in games on his own, with an engine grade."""
    from services.coaching_relationship import independent_game

    colour = {str(g.get("game_id")): g.get("user_color") for g in games or [] if independent_game(g)}
    p_err = p_n = c_err = c_n = 0
    for r in rows or []:
        mine = colour.get(str(r.get("game_id")))
        if not mine or (r.get("color") and r.get("color") != mine):
            continue
        try:
            cost = float(r.get("cp_loss"))
        except (TypeError, ValueError):
            continue
        if not r.get("execution_quality"):
            continue                       # ungraded: a stored 0 is not a good move
        err = cost >= DEVELOP_MISTAKE_CP
        if under_pressure(r.get("fen_before")):
            p_n += 1
            p_err += err
        else:
            c_n += 1
            c_err += err
    return p_err, p_n, c_err, c_n


def pressure_gap(p_err: int, p_n: int, c_err: int, c_n: int) -> bool:
    """More mistakes under pressure than when calm, by a two-proportion test
    at 95% (z > 1.96). Too few moves on either side is no gap."""
    if p_n < DEVELOP_MIN_MOVES or c_n < DEVELOP_MIN_MOVES:
        return False
    pooled = (p_err + c_err) / (p_n + c_n)
    se = (pooled * (1 - pooled) * (1 / p_n + 1 / c_n)) ** 0.5
    return se > 0 and (p_err / p_n - c_err / c_n) / se > 1.96


async def develop_lead_from_games(db, user_id: str) -> Optional[Tuple[str, str]]:
    """("probe", "pressure") when his last DEVELOP_GAMES games show more
    mistakes under pressure, ("calculation", "games") when they are read and
    do not, None when no game is read. Indexed reads by user_id; never raises."""
    from services.player_coach_file import dedupe_games
    from services.coaching_relationship import independent_game
    from services.standard_chess import without_variants

    try:
        found = await db.games.find({"user_id": user_id, "is_analyzed": True}, _HABIT_GAME_FIELDS) \
            .sort("played_at_utc", -1).limit(DEVELOP_GAMES + 8).to_list(None)
        games = [g for g in dedupe_games(without_variants(found)) if independent_game(g)][:DEVELOP_GAMES]
        if not games:
            return None
        rows = await db.move_observations.find(
            {"user_id": user_id, "game_id": {"$in": [g["game_id"] for g in games]}},
            {"_id": 0, "game_id": 1, "color": 1, "fen_before": 1, "cp_loss": 1, "execution_quality": 1}
        ).to_list(None)
    except Exception:                                          # noqa: BLE001
        logger.exception("develop: games unread for %s", user_id)
        return None
    if pressure_gap(*pressure_counts(games, rows)):
        return "probe", "pressure"
    return "calculation", "games"


async def develop_closed(db, user_id: str, shown: Sequence[Mapping[str, Any]] = ()) -> frozenset:
    """The Develop kinds that cannot fill a visit for him now, so the card
    does not send him to a page that runs out (20 Dec: the probe row asked a
    600 for five answers when two positions were left).

    probe: the page's own serving rule, played through for a whole visit.
    calculation: it is made from his own games, so it needs a read one.
    `shown`: today's rows. A Develop row already on his card stays open: after
    three of five answers fewer than five are left, and it must not change
    under him. Never raises; a failed read closes nothing."""
    from services import probe_serving
    from services.detector_probe import load_item_bank

    on_card = {t.get("develop") for t in shown if t.get("slot") == "develop" and not t.get("done_at")}
    closed = set()
    try:
        if "probe" not in on_card:
            answered = await db.diagnostic_probe_attempts.find({"user_id": user_id}, {"_id": 0}).to_list(2000)
            if not probe_serving.can_serve(load_item_bank(), answered, DEVELOP_PROBE_ROW,
                                           await student_level(db, user_id), DEVELOP_KINDS["probe"]["count"]):
                closed.add("probe")
        if "calculation" not in on_card and not await db.games.find_one(
                {"user_id": user_id, "is_analyzed": True}, {"_id": 1}):
            closed.add("calculation")
    except Exception:                                          # noqa: BLE001
        logger.exception("develop: what is left unread for %s", user_id)
    return frozenset(closed)


async def develop_lead(db, user_id: str, lesson: Optional[Mapping[str, Any]]) -> Optional[Tuple[str, str]]:
    """The Develop kind his evidence asks for first (see DEVELOP_LEAD_WORDS)."""
    need = (lesson or {}).get("develop_need")
    if need in DEVELOP_KINDS:
        return need, "lesson"
    return await develop_lead_from_games(db, user_id)


def build_tasks(file: Mapping[str, Any], week_done: Mapping[str, Any], history: Sequence[Mapping[str, Any]],
                today: date, game: Optional[Mapping[str, Any]] = None,
                priority: Sequence[str] = (), plan: Optional[Mapping[str, Any]] = None,
                due: Optional[Mapping[str, Any]] = None,
                lead_task: Optional[Mapping[str, Any]] = None,
                own: Optional[Mapping[str, set]] = None,
                closed: Iterable[str] = ()) -> List[Dict[str, Any]]:
    """The long list for the day, in order: fix, new, look back, develop, play.
    `plan` / `due`: the curriculum's NEW picks and look back (see `curriculum`);
    `due` is {} when the curriculum is in use and nothing is due.
    `lead_task`: the lead objective's next step (`objective_task`); it takes
    its own slot, and what that slot would have held waits for a later day
    (9C phase 2, item 11). It is marked `lead`, so the card never cuts it
    (`shown`)."""
    tasks = _build_tasks(file, week_done, history, today, game, priority, plan, due, own, closed)
    slot = (lead_task or {}).get("slot")
    if not slot or slot not in SLOT_ORDER:
        return tasks
    if slot == "play" and (plan or {}).get("stage") in ("rules", "first_game"):
        return tasks
    row = {**lead_task, "lead": True}
    out = [t for t in tasks if t.get("slot") != slot and t.get("id") != row.get("id")]
    at = next((i for i, t in enumerate(out) if SLOT_ORDER.index(t.get("slot")) > SLOT_ORDER.index(slot)), len(out))
    out.insert(at, row)
    return out


def _build_tasks(file: Mapping[str, Any], week_done: Mapping[str, Any], history: Sequence[Mapping[str, Any]],
                 today: date, game: Optional[Mapping[str, Any]] = None,
                 priority: Sequence[str] = (), plan: Optional[Mapping[str, Any]] = None,
                 due: Optional[Mapping[str, Any]] = None,
                 own: Optional[Mapping[str, set]] = None,
                 closed: Iterable[str] = ()) -> List[Dict[str, Any]]:
    done_ids = done_new_ids(history)
    tasks: List[Dict[str, Any]] = []
    fix = pick_fix(file, week_done, last_fix_answer(history))
    if fix:
        tasks.append({**fix, "slot": "fix"})
    # The curriculum's level (level_of): with no rating, the one the drill
    # it links to will also use (motif_drill_service._rating_for).
    level = (plan or {}).get("level") or file.get("rating")
    new = pick_new(level, file.get("traps"), done_ids, kind_order(history), game, priority,
                   plan, own if own is not None else own_opening_refs(file))
    if new:
        tasks.append({**new, "slot": "new"})
    look = pick_look_back(history, today, due)
    if look:
        tasks.append({**look, "slot": "look_back"})
    stage = (plan or {}).get("stage")
    develop = pick_develop(history, today, level, stage, (plan or {}).get("develop_lead"), closed)
    if develop:
        tasks.append({**develop, "slot": "develop"})
    if stage == "rules":
        # Still learning how the pieces move: no game yet.
        return tasks
    play = FIRST_GAME if stage == "first_game" else pick_play(file, new)
    tasks.append({**play, "slot": "play"})
    return tasks


# --------------------------------------------------------------------------
# Done
# --------------------------------------------------------------------------
def clock_of(pgn: Any) -> Optional[str]:
    from services.play_advice import clock_name

    m = _TC.search(str(pgn or ""))
    return clock_name(int(m.group(1)), int(m.group(2))) if m else None


# "Find the better move in one of your games" is done by a guess on the
# board, never by opening the game (tester report 14 Dec, item 1; decided by
# the coordinator: option A). The row opens the review with `find=1`, which
# asks for the move before showing it; the guess is graded by
# /lab/evaluate-move and stored in puzzle_attempts as "<game>_m<move>". That
# row, today, is the only proof: not the open, not a plan-card click.
FIND_FIRST = "attempt"


def find_puzzle_id(task: Mapping[str, Any]) -> Optional[str]:
    """The puzzle id a fix:find row's guess is stored under, or None when
    the row is not one or names no move."""
    if task.get("slot") != "fix" or task.get("plan_action") != "find":
        return None
    game_id, _, move = str(task.get("ref") or "").rpartition(":")
    url = str(task.get("url") or "")
    if not game_id or not move.isdigit() or "move=" not in url:
        return None
    return f"{game_id}_m{move}"


def served(task: Mapping[str, Any]) -> Mapping[str, Any]:
    """A task as the pages get it. A fix:find row opens the review in
    find-first mode and says it ticks from the guess, so no page ticks it on
    opening. Done at serve time, so rows stored before this change get it too."""
    if not find_puzzle_id(task):
        return task
    url = str(task["url"])
    if "find=1" not in url:
        url += ("&" if "?" in url else "?") + "find=1"
    return {**task, "url": url, "ticks": FIND_FIRST}


def apply_proofs(tasks: List[Dict[str, Any]], attempts_by_topic: Mapping[str, int],
                 clocks_today: Mapping[str, int], week_done: Mapping[str, Any], now: datetime,
                 classes_today: Optional[Mapping[Tuple[str, str], int]] = None,
                 games_ended: Optional[Iterable[str]] = None,
                 found_today: Optional[Iterable[str]] = None,
                 develop_today: Optional[Mapping[str, int]] = None,
                 lessons_finished: Optional[Iterable[str]] = None) -> bool:
    """Ticks tasks whose proof now exists. Returns True when anything changed.
    `classes_today`: (class id, "class", "recall" or "practice") -> First Steps sessions
    of it finished today; a class task is done when one is, passed or not.
    `games_ended`: Apply task ids whose game, started from that row, has ended
    (applied_games_ended). Opening the row is not doing it.
    `found_today`: puzzle ids he guessed on today (find_attempts). A fix:find
    row is done by one of those and by nothing else. `develop_today`: develop
    kind -> answers he gave today on its page (develop_answers).
    `lessons_finished`: AI lesson ids the builder marks finished."""
    ended = set(games_ended or ())
    found = set(found_today or ())
    done = (week_done or {}).get("done") or {}
    changed = False
    for t in tasks:
        if t.get("done_at"):
            continue
        ok = False
        if t.get("action") in ("puzzles", "lesson"):
            # A lesson task's topic is its coach-memory topic (lesson:...),
            # counted by _proofs from today's answers; never a puzzle topic.
            ok = attempts_by_topic.get(t.get("topic"), 0) >= int(t.get("count") or 1)
        elif t.get("action") == "games":
            ok = clocks_today.get(t.get("clock"), 0) >= int(t.get("count") or 1)
        elif t.get("action") == "class":
            kind = "practice" if t.get("practice") else ("recall" if t.get("recall") else "class")
            ok = (classes_today or {}).get((t.get("class_id"), kind), 0) > 0
        elif find_puzzle_id(t):
            ok = find_puzzle_id(t) in found
        elif t.get("slot") == "develop":
            ok = (develop_today or {}).get(t.get("develop"), 0) >= int(t.get("count") or 1)
        elif t.get("kind") == "ai_lesson":
            ok = t.get("lesson_id") in set(lessons_finished or ())
        elif t.get("slot") == "fix" and t.get("step_key"):
            ok = t.get("ref") in ((done.get(t["step_key"]) or {}).get(t.get("plan_action")) or [])
        elif t.get("slot") == "play" and t.get("id") in ended:
            ok = True
        if ok:
            t["done_at"] = now
            changed = True
    return changed


def shown(doc: Mapping[str, Any]) -> List[Mapping[str, Any]]:
    """The rows the card shows: the first SIZES[size] rows, except that the
    lead objective's step is never cut (9C phase 2, option A, coordinator
    17 Dec). When it sits below the cut it takes the place of the last
    shown row the student has not touched; with every shown row touched,
    the card stays as it is."""
    tasks = list(doc.get("tasks") or [])
    n = SIZES.get(doc.get("size"), SIZES[DEFAULT_SIZE])
    head, rest = tasks[:n], tasks[n:]
    lead = next((t for t in rest if t.get("lead")), None)
    if lead is None or any(t.get("lead") for t in head):
        return head
    touched = touched_ids(doc)
    at = next((i for i in range(len(head) - 1, -1, -1) if head[i].get("id") not in touched), None)
    if at is None:
        return head
    head[at] = lead
    return head


def day_state(doc: Optional[Mapping[str, Any]]) -> str:
    if not doc:
        return "none"
    tasks = shown(doc)
    n = sum(1 for t in tasks if t.get("done_at"))
    return "done" if tasks and n == len(tasks) else "part" if n else "none"


# --------------------------------------------------------------------------
# Reading and writing
# --------------------------------------------------------------------------
async def _class_proofs(db, user_id: str, tasks: Sequence[Mapping[str, Any]], day: date, tz
                        ) -> Dict[Tuple[str, str], int]:
    """First Steps sessions finished today, for the day's class tasks."""
    from services import first_steps as fs

    if not any(t.get("action") == "class" and not t.get("done_at") for t in tasks):
        return {}
    from services.curriculum_map import _aware, class_sessions

    start, end = (_aware(b) for b in day_bounds_utc(day, tz))
    out: Dict[Tuple[str, str], int] = {}
    # The sessions store their times as ISO text (routes/academy._now), so a
    # date range in the query matches none of them: compare parsed times.
    for r in await class_sessions(db, user_id):
        finished = _aware(r.get("finished_at"))
        if finished and start <= finished < end:
            key = (r.get("class_id"), r.get("kind"))
            out[key] = out.get(key, 0) + 1
    return out


async def _proofs(db, user_id: str, tasks: Sequence[Mapping[str, Any]], day: date, tz) -> Tuple[Dict[str, int], Dict[str, int]]:
    start, end = day_bounds_utc(day, tz)
    topics = [t["topic"] for t in tasks if t.get("action") == "puzzles" and not t.get("done_at")]
    attempts: Dict[str, int] = {}
    if topics:
        async for a in db.puzzle_attempts.find({"user_id": user_id, "topic": {"$in": topics}, "at": {"$gte": start, "$lt": end}},
                                               {"_id": 0, "topic": 1}):
            attempts[a["topic"]] = attempts.get(a["topic"], 0) + 1
    lesson_topics = [t["topic"] for t in tasks if t.get("action") == "lesson" and not t.get("done_at")]
    if lesson_topics:
        attempts.update(await lesson_answers_today(db, user_id, lesson_topics, start, end))
    clocks: Dict[str, int] = {}
    if any(t.get("action") == "games" and not t.get("done_at") for t in tasks):
        from services.standard_chess import is_variant_game

        async for g in db.games.find({"user_id": user_id, "played_at_utc": {"$gte": start, "$lt": end}},
                                     {"_id": 0, "pgn": 1, "opening": 1}):
            if is_variant_game(g):
                continue                 # a Racing Kings game is not today's game
            c = clock_of(g.get("pgn"))
            if c:
                clocks[c] = clocks.get(c, 0) + 1
    return attempts, clocks


async def lesson_answers_today(db, user_id: str, topics: Sequence[str], start: datetime,
                               end: datetime) -> Dict[str, int]:
    """Answers kept today in coach memory (answer_memory.record_answer) under
    each lesson topic. A tap that names the threat is not an answer to a
    position (ref id ending ":threat"), so it does not count."""
    out: Dict[str, int] = {}
    async for doc in db.coaching_topics.find({"user_id": user_id, "topic_key": {"$in": list(topics)}},
                                             {"_id": 0, "topic_key": 1, "events": 1}):
        n = 0
        for e in doc.get("events") or ():
            at = e.get("at")
            if isinstance(at, datetime) and at.tzinfo is None:
                at = at.replace(tzinfo=timezone.utc)
            rid = str((e.get("ref") or {}).get("id") or "")
            if e.get("answer") and isinstance(at, datetime) and start <= at < end and not rid.endswith(":threat"):
                n += 1
        out[doc["topic_key"]] = n
    return out


async def close_fix_row(db, user_id: str, puzzle_id: str, at: Optional[datetime] = None) -> bool:
    """The answer closes its FIX row (9G journey, item 2). Until now only a
    Home open on the same day ticked it (apply_proofs, from find_attempts), so
    a student who answered and left got no credit, and the next day read an
    older answer. The row closed is the newest day holding it open, on or
    before the day of the answer; the plan's work moves on as Home would move
    it (record_activity). Atomic on the open row, so a Home open at the same
    moment never ticks it twice. Returns True when a row was closed. Never
    raises."""
    try:
        game_id, _, move = str(puzzle_id or "").rpartition("_m")
        if not game_id or not move.isdigit():
            return False
        task_id = f"fix:find:{game_id}:{move}"
        at = at if isinstance(at, datetime) else datetime.now(timezone.utc)
        if at.tzinfo is None:
            at = at.replace(tzinfo=timezone.utc)
        open_row = {"$elemMatch": {"id": task_id, "done_at": None}}
        docs = await db[COLLECTION].find({"user_id": user_id, "tasks": open_row},
                                         {"_id": 0, "day": 1, "tz": 1, "tasks": 1}
                                         ).sort("day", -1).limit(3).to_list(None)
        doc = next((d for d in docs if str(d.get("day") or "") <= local_day(at, zone(d.get("tz"))).isoformat()),
                   None)
        if not doc:
            return False
        res = await db[COLLECTION].update_one({"user_id": user_id, "day": doc["day"], "tasks": open_row},
                                              {"$set": {"tasks.$.done_at": at}})
        if not getattr(res, "modified_count", 0):
            return False
        row = next((t for t in doc.get("tasks") or [] if t.get("id") == task_id), {})
        if row.get("step_key"):
            from services import player_coach_file as pcf

            await pcf.record_activity(db, user_id, row["step_key"], "find", row.get("ref") or "", now=at)
        return True
    except Exception:                                          # noqa: BLE001
        logger.exception("fix row not closed for %s", user_id)
        return False


async def find_attempts(db, user_id: str, tasks: Sequence[Mapping[str, Any]], day: date, tz) -> set:
    """The fix:find puzzle ids he made a guess on today, right or wrong.
    One indexed read (puzzle_attempts user_id + puzzle_id)."""
    ids = [find_puzzle_id(t) for t in tasks if find_puzzle_id(t) and not t.get("done_at")]
    if not ids:
        return set()
    start, end = day_bounds_utc(day, tz)
    rows = await db.puzzle_attempts.find(
        {"user_id": user_id, "puzzle_id": {"$in": ids}, "at": {"$gte": start, "$lt": end}},
        {"_id": 0, "puzzle_id": 1}).to_list(None)
    return {r["puzzle_id"] for r in rows if r.get("puzzle_id")}


async def develop_answers(db, user_id: str, tasks: Sequence[Mapping[str, Any]], day: date, tz) -> Dict[str, int]:
    """Develop kind -> answers he gave today on its page. Indexed reads by
    user_id; the probe stores its time as ISO text, the calculation test as a
    date, so each is compared in its own form."""
    kinds = {t.get("develop") for t in tasks if t.get("slot") == "develop" and not t.get("done_at")}
    if not kinds:
        return {}
    start, end = day_bounds_utc(day, tz)
    out: Dict[str, int] = {}
    if "calculation" in kinds:
        out["calculation"] = await db.calculation_test_attempts.count_documents(
            {"user_id": user_id, "created_at": {"$gte": start, "$lt": end}})
    if "probe" in kinds:
        out["probe"] = await db.diagnostic_probe_attempts.count_documents(
            {"user_id": user_id, "skipped": {"$ne": True},
             "created_at": {"$gte": start.isoformat(), "$lt": end.isoformat()}})
    if CLOCK_DEVELOP in kinds:
        # His clock tries today: practice_completed events on the clock
        # topic from clock practice. One indexed read of his topic document.
        from services import clock_practice as clk
        from services.coaching_relationship import COLLECTION as TOPICS

        doc = await db[TOPICS].find_one({"user_id": user_id, "topic_key": clk.TOPIC}, {"_id": 0, "events": 1})
        out[CLOCK_DEVELOP] = sum(
            1 for e in (doc or {}).get("events") or []
            if e.get("type") == "practice_completed" and e.get("surface") == clk.SOURCE
            and start <= (_aware_time(e.get("at")) or start - timedelta(days=1)) < end)
    return out


async def lessons_finished(db, user_id: str, tasks: Sequence[Mapping[str, Any]], day: str,
                           tz: Optional[str] = None) -> set:
    """The AI lesson ids on the card that the builder marks finished. One
    read, only while such a row is not done."""
    waiting = {t.get("lesson_id") for t in tasks if t.get("kind") == "ai_lesson" and not t.get("done_at")}
    if not waiting:
        return set()
    lesson = await ai_lesson(db, user_id, day, tz)
    lid = str((lesson or {}).get("lesson_id") or "")
    return {lid} if lid in waiting and (lesson or {}).get("finished_at") else set()


def task_game(task: Mapping[str, Any]) -> Optional[str]:
    """The game a task opens, if it opens one."""
    position = task.get("position") or {}
    if position.get("source_game_id"):
        return str(position["source_game_id"])
    url = str(task.get("url") or "")
    if url.startswith("/game/"):
        return url[len("/game/"):].split("?", 1)[0].split("/", 1)[0] or None
    return None


async def _without_variant_tasks(db, user_id: str, doc: Dict[str, Any], file: Mapping[str, Any],
                                 week_done: Mapping[str, Any], store: bool) -> Dict[str, Any]:
    """A stored day keeps the tasks it was made with. One that opens a
    variant game (checked again by services/standard_chess) is taken out; a
    FIX is picked again from the file, which has no variant game in it
    (routes/home.coach_file_for), and the day is stored with it so the tick
    lands on the task shown (tester, 14 Dec: FIX opened a Racing Kings game)."""
    from services.standard_chess import variant_ids

    tasks = list(doc.get("tasks") or [])
    try:
        bad = await variant_ids(db, [task_game(t) for t in tasks])
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("daily plan: variant check failed (%s)", str(exc)[:120])
        return doc
    if not bad:
        return doc
    kept: List[Dict[str, Any]] = []
    for t in tasks:
        if task_game(t) not in bad:
            kept.append(t)
            continue
        if t.get("slot") == "fix":
            again = pick_fix(file, week_done)
            if again and task_game(again) not in bad and all(k.get("id") != again["id"] for k in tasks):
                kept.append({**again, "slot": "fix"})
    doc = {**doc, "tasks": kept}
    if store:
        await db[COLLECTION].update_one({"user_id": user_id, "day": doc["day"]}, {"$set": {"tasks": kept}})
    return doc


PREP_COLLECTION = "teaching_game_prep"
_preparing: set = set()
_prep_tasks: set = set()  # keeps the background tasks referenced until they finish


async def _his_games(db, user_id: str, with_pgn: bool = False) -> List[Dict[str, Any]]:
    from services import teaching_games as tg

    from services.standard_chess import without_variants

    fields = {"_id": 0, "game_id": 1, "opening": 1, "user_color": 1, "is_analyzed": 1,
              "platform": 1, "rated": 1}
    if with_pgn:
        fields["pgn"] = 1
    # A variant's "opening" is not an opening to teach (standard_chess).
    return without_variants(await db.games.find({"user_id": user_id}, fields)
                            .sort("played_at_utc", -1).limit(tg.OPENINGS_READ).to_list(None))


async def _idea_record(db, user_id: str, games: Sequence[Mapping[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """What his games and theme puzzles show, idea by idea (services/idea_knowledge.py).
    Each row also says what his OWN games show (`own_games_state`): only games
    he played on his own can make an idea known (coaching_relationship.
    independent_game); a coach game is assisted practice."""
    from services import coaching_relationship as cr
    from services import idea_knowledge as ik

    analysed = [g for g in games if g.get("is_analyzed")]
    return await ik.load(db, user_id, [g["game_id"] for g in analysed],
                         own_ids=[g["game_id"] for g in analysed if cr.independent_game(g)])


async def _priority(db, user_id: str, games: Sequence[Mapping[str, Any]],
                    rec: Optional[Mapping[str, Any]] = None) -> List[str]:
    """The ideas he misses in his own games, most missed first."""
    from services import idea_knowledge as ik
    from services.topic_practice_themes import daily_themes

    rec = rec if rec is not None else await _idea_record(db, user_id, games)
    return [k for k in ik.to_teach(rec) if k in daily_themes()]


async def _knowledge_and_game(db, user_id: str, file: Mapping[str, Any],
                              history: Sequence[Mapping[str, Any]]
                              ) -> Tuple[List[str], Optional[Dict[str, Any]], Dict[str, Dict[str, Any]]]:
    """The ideas he misses, the teaching game prepared for him in the
    background (finding one takes seconds, so Home never waits for it), and
    the idea record they were read from."""
    rec = await _idea_record(db, user_id, await _his_games(db, user_id))
    priority = await _priority(db, user_id, (), rec)
    prep = await db[PREP_COLLECTION].find_one({"user_id": user_id}, {"_id": 0, "game": 1})
    game = (prep or {}).get("game")
    if game and f"game:{game.get('puzzle_id')}" in done_new_ids(history):
        game = None
    return priority, game, rec


async def _beginner_inputs(db, user_id: str) -> Tuple[Optional[str], frozenset, Optional[str]]:
    """What First Steps needs about him: the level he told us at /welcome,
    the habits his own coaching is about (the active objective and every
    watched topic, curriculum_map.habits_in_focus), and the objective's name.
    Never raises: a missing input only means fewer habits taught."""
    from services import coaching_relationship as cr
    from services import curriculum_map as cm

    said = objective_key = objective = None
    watched: List[str] = []
    try:
        said = ((await db.users.find_one({"user_id": user_id}, {"_id": 0, "self_assessed_level": 1})) or {}
                ).get("self_assessed_level")
        # The week's lead (9C phase 2, item 10: the day card is a moved reader).
        from services.coaching_objective import lead_objective, objective_title

        obj = await lead_objective(db, user_id) or {}
        objective_key = obj.get("topic_key")
        if obj.get("chosen_from") == "coach_lead":
            objective = obj.get("title")
        else:
            objective = objective_title(objective_key) if objective_key else None
        async for d in db[cr.COLLECTION].find({"user_id": user_id, "watch": {"$exists": True}},
                                              {"_id": 0, "topic_key": 1, "watch": 1, "events": {"$slice": -50}}):
            if cr.on_watchlist(d) and not str(d.get("topic_key") or "").startswith("lesson:"):
                watched.append(str(d["topic_key"]))
    except Exception:
        import logging

        logging.getLogger(__name__).exception("first steps inputs unread for %s", user_id)
    return said, cm.habits_in_focus(objective_key, watched), objective


# Habits from his own evidence (curriculum_map.habit_status). The fields
# coaching_relationship.chances reads, and the game fields its filters need.
_HABIT_GAME_FIELDS = {"_id": 0, "game_id": 1, "platform": 1, "rated": 1, "user_color": 1, "opening": 1,
                      "variant": 1, "played_at_utc": 1, "played_at": 1, "user_rating": 1}
_HABIT_ROW_FIELDS = {"_id": 0, "game_id": 1, "ply": 1, "move_number": 1, "color": 1,
                     "fen_before": 1, "move_san": 1, "move_uci": 1,
                     "responded_to_threat": 1, "ignored_opponent_threat": 1,
                     "destination_safety_exact.eligible": 1, "destination_safety_exact.outcome": 1,
                     "tactic_opportunity": 1, "execution_quality": 1, "cp_loss": 1}


async def habit_evidence(db, user_id: str
                         ) -> Tuple[int, Dict[str, Dict[str, int]], Dict[str, Any], Optional[str]]:
    """(games read, chances per habit, diagnostic reading, rating band): his last
    curriculum_map.HABIT_RECENT_GAMES analysed standard games on his own, and
    his diagnostic answers. Indexed reads by user_id; never raises (no
    evidence read is no evidence, never a weakness)."""
    from services import curriculum_map as cm
    from services.coaching_relationship import independent_game
    from services.player_coach_file import dedupe_games
    from services.standard_chess import without_variants

    games_read, chances, reading, band = 0, {}, {}, None
    try:
        found = await db.games.find({"user_id": user_id, "is_analyzed": True}, _HABIT_GAME_FIELDS) \
            .sort("played_at_utc", -1).limit(cm.HABIT_RECENT_GAMES + 8).to_list(None)
        games = [g for g in dedupe_games(without_variants(found)) if independent_game(g)][:cm.HABIT_RECENT_GAMES]
        ids = [g["game_id"] for g in games]
        rows = await db.move_observations.find({"user_id": user_id, "game_id": {"$in": ids}},
                                               _HABIT_ROW_FIELDS).to_list(None) if ids else []
        games_read, chances = len(games), cm.habit_chances(games, rows)
        # His band from the same games, as the coach file reads it (the
        # median rating; None = pooled peer rate, never a guessed band).
        from services.player_coach_plan import rating_band_of

        band = rating_band_of(games)
    except Exception:                                          # noqa: BLE001
        logger.exception("habit evidence: games unread for %s", user_id)
    try:
        from services.diagnostic_reader import load_diagnostic_reading

        reading = await load_diagnostic_reading(db, user_id, analyzed_games=games_read)
    except Exception:                                          # noqa: BLE001
        logger.exception("habit evidence: diagnostic unread for %s", user_id)
    return games_read, chances, reading, band


async def habit_needs(db, user_id: str, standings: Mapping[str, Any], focus: Iterable[str] = (),
                      rating: Optional[int] = None) -> Tuple[frozenset, Dict[str, str]]:
    """(habits he may be offered, what the evidence says per habit).

    `rating` is the level he is taught at (level_of). With it, a class he
    merely started no longer comes back above that habit's ceiling -- see
    curriculum_map.needed_habits.
    """
    from services import curriculum_map as cm

    ideas = cm.curriculum_map()
    games_read, chances, reading, band = await habit_evidence(db, user_id)
    status = cm.habit_status(ideas, standings, chances, games_read, focus, reading, band, rating)
    return cm.needed_habits(status, ideas, rating), status


# The rules classes end with checkmate (data/first_steps_classes.json).
LAST_RULES_CLASS = "steps:checkmate"


async def _stage(db, user_id: str, new_to_chess: bool, standings: Mapping[str, Any]) -> Optional[str]:
    """Where a student who told us they are new to chess stands:
    "rules" until the checkmate class is passed (no game on the card, and Home
    hides its game and diagnostic buttons); then "first_game" until he has
    finished a game against the coach. None for everyone else."""
    if not new_to_chess:
        return None
    st = standings.get(LAST_RULES_CLASS)
    if not (st and st.moved_on):           # passed (may move on), not "knows it"
        return "rules"
    played = await db.coach_sessions.find_one({"user_id": user_id, "ended_at": {"$exists": True, "$ne": None}},
                                              {"_id": 1})
    return None if played else "first_game"


def level_of(rating: Optional[int], said: Optional[str]) -> int:
    """The level he is taught at: his rating, else what he told us at
    /welcome (settings.SELF_ASSESSED_LEVELS), else 1200. The one rule for the
    day card and for the puzzles its links open."""
    from routes.settings import SELF_ASSESSED_LEVELS

    return int(rating or SELF_ASSESSED_LEVELS.get(said or "") or 1200)


async def student_level(db, user_id: str) -> int:
    """level_of from what is stored: the coach file's rating, and his answer at
    /welcome. Two indexed reads by user_id."""
    from services import player_coach_file as pcf

    file = await db[pcf.COLLECTION].find_one({"user_id": user_id}, {"_id": 0, "rating": 1}) or {}
    user = await db.users.find_one({"user_id": user_id}, {"_id": 0, "self_assessed_level": 1}) or {}
    return level_of(file.get("rating"), user.get("self_assessed_level"))


# The idea a coach game's ending taught as new leads the NEW for this long.
COACH_GAME_DAYS = 2


async def last_coach_game_idea(db, user_id: str, standings: Mapping[str, Any], ready: Sequence[str],
                               now: datetime, ready_for=None) -> Optional[str]:
    """The idea his last finished /play-with-coach-2 game ended on as new
    (services/coach_game_idea.py), if that game ended in the last
    COACH_GAME_DAYS. Worked out again from the game itself: nothing stored."""
    from services import coach_game_idea as cgi

    doc = await db.coach_sessions.find_one(
        # A resigned game is finished too: its end screen taught the idea.
        {"user_id": user_id, "pwc2": True, "status": {"$in": ["completed", "resigned"]}},
        {"_id": 0, "move_history": 1, "coaching_decisions": 1, "user_color": 1, "user_rating": 1, "ended_at": 1},
        sort=[("created_at", -1)])
    ended = _aware_time((doc or {}).get("ended_at"))
    if not doc or ended is None or now - ended > timedelta(days=COACH_GAME_DAYS):
        return None
    if ready_for is not None:
        # `ready_for(habits the game proved)`: what he is ready for, with
        # the game's own proven habits counted as evidence.
        proven = frozenset(m["idea"] for m in cgi.proven_moments(doc) if m["idea"].startswith("steps:"))
        ready = ready_for(proven)
    return cgi.game_idea_for_tomorrow(doc, standings, ready)


def _aware_time(value: Any) -> Optional[datetime]:
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    if not isinstance(value, datetime):
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


async def next_new_task(db, user_id: str, now: Optional[datetime] = None) -> Optional[Dict[str, Any]]:
    """Today's NEW as his day card has it, while it is not done; else the one
    the card would pick next. Writes nothing (the end of a coach game reads it:
    services/coach_game_idea)."""
    from services import player_coach_file as pcf

    now = now or datetime.now(timezone.utc)
    day = local_day(now, zone(None))
    doc = await db[COLLECTION].find_one({"user_id": user_id, "day": day.isoformat()}, {"_id": 0, "tasks": 1})
    task = next((t for t in (doc or {}).get("tasks") or [] if t.get("slot") == "new"), None)
    if task and not task.get("done_at") and task.get("url"):
        return task
    history = await db[COLLECTION].find({"user_id": user_id, "day": {"$lt": day.isoformat()}},
                                        {"_id": 0, "day": 1, "tasks": 1}).sort("day", -1).limit(60).to_list(None)
    file = await db[pcf.COLLECTION].find_one({"user_id": user_id}, {"_id": 0, "rating": 1}) or {}
    plan, _ = await curriculum(db, user_id, file.get("rating"), history, day, {}, [])
    if not plan:
        return None
    done = done_new_ids(history) | ({task["id"]} if task else set())
    for family in ("basics", "tactic", "knowledge"):
        if task and (plan.get(family) or {}).get("id") in (task.get("id"), task.get("of")):
            plan = {**plan, family: None}
    return pick_new(plan.get("level"), {}, done, kind_order(history), None, (), plan)


async def objective_picks(db, user_id: str, ideas: Mapping[str, Any]
                          ) -> Tuple[List[str], frozenset, Optional[str]]:
    """What his objectives tell the picker (Step 9C phase 1b), as the
    picker's own inputs: (missed, focus, objective title).

    - a SEEN Repair or Learn objective on a map idea joins `missed`: his
      games or his answers showed he lacks it, so it is not presumed known
      and it reads "in your games". A seen objective whose topic is not a
      map idea (an investigation, lesson:investigate:...) gives the ideas of
      the checking items he missed (those voted "confirm"), each item's own
      `idea`. This is the ONE path from an objective into `missed`
      (agreed with 9D, 17 Dec: no second argument);
    - ONE idea gets `focus`, with its objective's title as `objective`, so
      it reads "part of what we are working on". Phase 2 (signed by Mohit
      17 Dec, "the variant"): the top SEEN objective takes it, not only a
      suspected Learn one. Order: seen Repair, else seen Learn, else
      suspected Learn. A seen objective's idea is its map idea, or for an
      investigation the first checking item he missed. Without this a seen
      idea only reads "in your games", and a tie on that reason goes to the
      idea with the lower window (S06: skewer over fork; S11: fork over the
      defensive move).
    An objective whose topic is not a map idea (a detector topic, a need:)
    gives the picker nothing. No objective: ([], frozenset(), None), so the
    picks are exactly what they were. Never raises."""
    try:
        from services import coaching_objective as co
        from services import coaching_relationship as cr

        docs = await db[cr.COLLECTION].find(
            {"user_id": user_id, "objective_plan": {"$exists": True}},
            {"_id": 0, "topic_key": 1, "events": 1, "objective_plan": 1, "objective_words": 1}
        ).to_list(length=OBJECTIVE_TOPICS_READ)
        strands = co.objectives_from(None, docs)["strands"]
        missed: List[str] = []
        # (rank, idea, title): the one focus idea is the lowest rank.
        candidates: List[Tuple[int, str, Optional[str]]] = []
        for rank_seen, strand in ((0, "repair"), (1, "learn")):
            obj = strands.get(strand) or {}
            key = str(obj.get("topic_key") or "")
            idea = key.split(":", 1)[1] if key.startswith("lesson:") else ""
            if obj.get("status") == "seen" and idea not in ideas:
                confirmed = {v.get("item") for v in obj.get("votes") or [] if v.get("vote") == "confirm"}
                found = [i["idea"] for i in obj.get("investigate") or []
                         if i.get("idea") in ideas and i["ref"]["id"] in confirmed and i["idea"] not in missed]
                missed += found
                if found:
                    candidates.append((rank_seen, found[0], obj.get("title")))
                continue
            if idea not in ideas:
                continue
            if obj.get("status") == "seen":
                missed.append(idea)
                candidates.append((rank_seen, idea, obj.get("title")))
            elif strand == "learn" and obj.get("status") == "suspected":
                candidates.append((2, idea, obj.get("title")))
        if not candidates:
            return missed, frozenset(), None
        _, idea, title = min(candidates, key=lambda c: c[0])
        return missed, frozenset({idea}), title
    except Exception:
        import logging

        logging.getLogger(__name__).exception("objectives unread for the picker, %s", user_id)
        return [], frozenset(), None


# Objective topics read per student for the picker: five strands, each a few
# topics over time; a cap on the read, not a judgement.
OBJECTIVE_TOPICS_READ = 50


async def curriculum(db, user_id: str, rating: Optional[int], history: Sequence[Mapping[str, Any]],
                     today_: date, rec: Mapping[str, Any], priority: Sequence[str],
                     game: Optional[Mapping[str, Any]] = None, now: Optional[datetime] = None
                     ) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
    """The curriculum's NEW picks and look back (services/curriculum_map.py,
    chessguru_tasks/CURRICULUM/scope.md). (None, None) if it cannot be read,
    so the day falls back to the old ladder rather than failing."""
    from services import curriculum_map as cm

    try:
        ideas = cm.curriculum_map()
        standings = await cm.load_standings(db, user_id, rec)
        said, focus, objective = await _beginner_inputs(db, user_id)
        # "I'm new" also means the rules classes are not presumed known.
        level = level_of(rating, said)
        new_to_chess = cm.new_to_chess(rating, said)
        # How the pieces move: only for a student who told us he is new to
        # chess. A habit: for him up to its ceiling; for everyone else only
        # when his own evidence says he needs it (curriculum_map.habit_status).
        first_steps = cm.first_steps_student(said)
        needs = None
        if not (first_steps or new_to_chess):
            needs, _ = await habit_needs(db, user_id, standings, focus, level)
        now = now or datetime.now(timezone.utc)
        opening_ideas = {}
        if game and isinstance(game.get("idea"), Mapping) and game.get("opening"):
            # next_game only looks in the openings his own games reach.
            opening_ideas[f"theme:{game['idea']['key']}"] = str(game["opening"])
        done_lessons = {f"skill:{i.split(':', 1)[1]}" for i in done_new_ids(history) if i.startswith("lesson:")}
        # The idea his last coach game ended on leads, with its own reason.
        from_game: List[str] = []
        try:
            habits = frozenset(focus) | {i for i in ideas if i.startswith("steps:")}

            def ready_for(proven: frozenset) -> List[str]:
                # A habit the game itself proved he missed is evidence too --
                # but ONE miss is not a reason to start a beginner class
                # someone of his level is past. Mohit, 20 Dec: a 1400 was
                # given "Spot every capture" after one missed free capture in
                # a coach game. The game may still talk about that moment;
                # it just does not set tomorrow's NEW. Below the ceiling,
                # unchanged.
                may_prove = cm.proved_in_one_game(proven, ideas, level)
                return [i.id for i in cm.ready_ideas(
                    ideas, standings, level, focus=habits, first_steps=first_steps,
                    needs=None if needs is None else needs | may_prove,
                    missed=[f"theme:{k}" for k in priority])]

            game_idea = await last_coach_game_idea(db, user_id, standings, (), now, ready_for=ready_for)
            if game_idea:
                from_game = [game_idea]
                if game_idea.startswith("steps:"):
                    focus = frozenset(focus) | {game_idea}
                    if needs is not None:
                        needs = needs | {game_idea}
        except Exception:
            import logging

            logging.getLogger(__name__).exception("last coach game unread for %s", user_id)
        # Step 9C 1b: his objectives reach the tactic and knowledge picks as
        # the picker's own inputs; its rules are untouched.
        obj_missed, obj_focus, obj_title = await objective_picks(db, user_id, ideas)
        plan = {
            "level": level,
            "tactic": cm.next_new(ideas, standings, level, now=now, family_order=("tactic",),
                                  opening_ideas=opening_ideas, skip=geometry_off_ids(ideas),
                                  missed=[f"theme:{k}" for k in priority] + obj_missed,
                                  from_game=from_game, needs=needs,
                                  focus=obj_focus, objective=obj_title),
            "knowledge": cm.next_new(ideas, standings, level, now=now, family_order=("knowledge",),
                                     skip=done_lessons, from_game=from_game, needs=needs,
                                     missed=obj_missed, focus=obj_focus, objective=obj_title),
        }
        plan["tactic"] = await lesson_link(db, user_id, plan["tactic"])
        offered = practice_offered(history)
        plan["basics"] = cm.next_new(ideas, standings, level, now=now, family_order=("basics",),
                                     new_to_chess=new_to_chess, focus=focus, objective=objective,
                                     practice_offered=offered, from_game=from_game, today=today_,
                                     first_steps=first_steps, needs=needs)
        if plan["basics"] and plan["basics"].get("practice"):
            from services import habit_positions as hp

            cid = plan["basics"]["id"].split(":", 1)[1]
            items = await _habit_positions(db, user_id, cid, level, today_, hp.PRACTICE_COUNT)
            if items:
                plan["basics"]["items"] = items
            else:
                # Every position already seen: no practice, the next class.
                plan["basics"] = cm.next_new(ideas, standings, level, now=now, family_order=("basics",),
                                             new_to_chess=new_to_chess, focus=focus, objective=objective,
                                             practice_offered=offered | {plan["basics"]["id"]}, today=today_,
                                             first_steps=first_steps, needs=needs)
        looks = look_back_days(history)
        due = cm.due_look_back(ideas, standings, looks, today_, rating=level, first_steps=first_steps,
                               needs=needs) or {}
        if str(due.get("id") or "").startswith("steps:"):
            practising = (plan.get("basics") or {}).get("items") or []
            due = {**due, **await _habit_position(db, user_id, due["id"].split(":", 1)[1], level, today_,
                                                  practising)}
        # Every lesson topic owed a look back today, for coach memory's
        # next_conversation (curriculum_map.lesson_look_backs_due).
        plan["look_backs_due"] = cm.all_due_topics(ideas, standings, looks, today_, rating=level,
                                                   first_steps=first_steps, needs=needs)
        plan["stage"] = await _stage(db, user_id, new_to_chess, standings)
        plan["ai_lesson"] = await ai_lesson(db, user_id, today_.isoformat())
        if not develop_done_this_week(history, today_):
            plan["develop_lead"] = await develop_lead(db, user_id, plan["ai_lesson"])
        return plan, due
    except Exception:
        import logging

        logging.getLogger(__name__).exception("curriculum read failed for %s", user_id)
        return None, None


async def prepare_game(db, user_id: str, rating: Optional[int]) -> None:
    """Find and keep his next teaching game (docs/daily_coach_plan_scope.md,
    section 9): the first idea he misses, then the ladder, in his openings,
    never one he has studied."""
    from services import teaching_games as tg
    from services.topic_practice_themes import daily_themes

    if user_id in _preparing:
        return
    _preparing.add(user_id)
    try:
        games = await _his_games(db, user_id, with_pgn=True)
        rec = await _idea_record(db, user_id, games)
        priority = await _priority(db, user_id, games, rec)
        themes = daily_themes()
        # The curriculum's next tactic idea first, so the real game teaches
        # the same idea the day card does.
        plan, _ = await curriculum(db, user_id, rating, [], date.today(), rec, priority)
        first = str(((plan or {}).get("tactic") or {}).get("id") or "").split(":", 1)[-1]
        lead = [first] if first in themes else []
        ideas = [themes[k] for k in lead] + [themes[k] for k in priority if k not in lead] + [
            themes[c["id"].split(":", 1)[1]] for c in theme_candidates(rating, set(), ())
            if c["id"].split(":", 1)[1] not in priority and c["id"].split(":", 1)[1] not in lead]
        studied = set()
        async for d in db[COLLECTION].find({"user_id": user_id, "tasks.kind": "game"}, {"_id": 0, "tasks": 1}):
            studied.update(t["id"].split(":", 1)[1] for t in d.get("tasks") or []
                           if t.get("kind") == "game" and t.get("done_at"))
        game = await tg.next_game(db, ideas, tg.his_openings(games), rating, studied)
        if game:
            # Look for "when it would not work" now, off the request, so the
            # study page opens without waiting for the engine.
            doc = await db[tg.COLLECTION].find_one({"puzzle_id": game["puzzle_id"]}, {"_id": 0})
            if doc:
                await tg.contrast_for(db, doc)
        await db[PREP_COLLECTION].update_one(
            {"user_id": user_id},
            {"$set": {"user_id": user_id, "game": game, "prepared_at": datetime.now(timezone.utc)}}, upsert=True)
    except Exception:
        import logging

        logging.getLogger(__name__).exception("teaching game prep failed for %s", user_id)
    finally:
        _preparing.discard(user_id)


def _needs_prep(doc: Mapping[str, Any], prep_game: Optional[Mapping[str, Any]]) -> bool:
    """A new game is wanted when there is none, or today's card uses it."""
    if not prep_game:
        return True
    return any(t.get("id") == f"game:{prep_game.get('puzzle_id')}" for t in doc.get("tasks") or [])


# --------------------------------------------------------------------------
# Apply: done when its game ends (HOME_AND_MY_COACH scope, piece 6)
# --------------------------------------------------------------------------
# A game "ends" when it is won, lost, drawn (status completed) or resigned.
# An abandoned game is not a finished one.
APPLY_ENDED = ("completed", "resigned")
APPLY_ACTIONS = ("open", "play_position")


async def day_task_of(db, user_id: str, raw: Any) -> Optional[Dict[str, str]]:
    """The Apply row a new game was started from, checked against this
    student's own day plan: {"id", "day"}, or None. The browser names the
    row; only a row that exists, on that day, in the Apply slot, is kept."""
    if not isinstance(raw, Mapping):
        return None
    task_id, day = raw.get("id"), raw.get("day")
    if not isinstance(task_id, str) or not isinstance(day, str) or not task_id or len(day) != 10:
        return None
    doc = await db[COLLECTION].find_one({"user_id": user_id, "day": day, "tasks.id": task_id},
                                        {"_id": 0, "tasks": 1})
    task = next((t for t in (doc or {}).get("tasks") or [] if t.get("id") == task_id), None)
    if not task or task.get("slot") != "play" or task.get("action") not in APPLY_ACTIONS:
        return None
    return {"id": task_id, "day": day}


async def applied_games_ended(db, user_id: str, day: str, tasks: Sequence[Mapping[str, Any]]) -> set:
    """The Apply task ids of `day` with a game, started from that row, that
    has ended. Marked at the start (coach_sessions.day_task), never guessed
    from the time."""
    ids = [t.get("id") for t in tasks if t.get("slot") == "play" and t.get("id") and not t.get("done_at")]
    if not ids:
        return set()
    rows = await db.coach_sessions.find(
        {"user_id": user_id, "day_task.day": day, "day_task.id": {"$in": ids},
         "status": {"$in": list(APPLY_ENDED)}},
        {"_id": 0, "day_task": 1}).to_list(None)
    return {r["day_task"]["id"] for r in rows if (r.get("day_task") or {}).get("id")}


# --------------------------------------------------------------------------
# The living plan (coordinator, 15 Dec: "each day should not be built once")
# --------------------------------------------------------------------------
# On every open the steps not yet started are picked again, with the same
# pickers that built the day, so a new game, a slip, a coach game or a rule
# change (R133) shows at once. What the student has touched never moves: a
# done step, the step he is in (session.activity), the steps the session
# finished, and an Apply row a coach game was started from. A step picked
# again with the same id keeps its stored copy, so nothing flickers.
SLOT_ORDER = ("fix", "new", "look_back", "develop", "play")
_USE_PREP = object()


def _slim_game(game: Optional[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    """The teaching game the day was built with, enough to build it again
    (game_task, pick_new, curriculum). prepare_game replaces the prepared one
    after the day is built; the day keeps its own."""
    if not game or not game.get("puzzle_id"):
        return None
    idea = game.get("idea") or {}
    return {"puzzle_id": game["puzzle_id"], "opening": game.get("opening"),
            "idea": {"key": idea.get("key"), "title": idea.get("title")}}


async def lead_for_day(db, user_id: str, now: datetime, write: bool = False) -> Optional[Dict[str, Any]]:
    """The week's lead (coaching_objective.objectives, 9C phase 2). Never
    raises: no lead only means the card has no lead step."""
    try:
        from services.coaching_objective import objectives

        return (await objectives(db, user_id, now=now, write=write)).get("lead")
    except Exception:                                          # noqa: BLE001
        logger.exception("daily plan: lead unread for %s", user_id)
        return None


async def _picks(db, user_id: str, file: Mapping[str, Any], week_done: Mapping[str, Any], day: date,
                 now: datetime, game: Any = _USE_PREP, write: bool = False,
                 shown: Sequence[Mapping[str, Any]] = ()):
    """(history, game, plan, tasks): the day as the pickers make it. `game`:
    the day's own teaching game; by default the one prepared in the background.
    `write`: the student's own visit may record a change of lead.
    `shown`: the rows already on today's card (develop_closed)."""
    history = await db[COLLECTION].find({"user_id": user_id, "day": {"$lt": day.isoformat()}},
                                        {"_id": 0, "day": 1, "size": 1, "tasks": 1}).sort("day", -1).limit(60).to_list(None)
    # His FIX answers, and the lesson for a wrong one, ride on the history
    # rows pick_fix and pick_look_back read (last_fix_answer).
    history = await with_fix_lesson(db, user_id, await fix_answers(db, user_id, history))
    priority, prepared, rec = await _knowledge_and_game(db, user_id, file, history)
    if game is _USE_PREP:
        game = prepared
    elif game and f"game:{game.get('puzzle_id')}" in done_new_ids(history):
        game = None
    plan, due = await curriculum(db, user_id, file.get("rating"), history, day, rec, priority, game, now=now)
    lead = await lead_for_day(db, user_id, now, write)
    level = (plan or {}).get("level") or file.get("rating")
    closed = await develop_closed(db, user_id, shown)
    lead_task = objective_task(lead, level, done_ids_all(history), day, history, closed)
    lead_task = lead_after_answer(lead_task, file, week_done, last_fix_answer(history))
    # His real repertoire, read from his games. own_opening_refs(file) is
    # the fallback inside build_tasks when this comes back empty.
    own = await student_repertoire(db, user_id)
    return history, game, plan, build_tasks(file, week_done, history, day, game, priority, plan, due,
                                            lead_task=lead_task, own=own or None, closed=closed)


async def _started_apply(db, user_id: str, day: str, tasks: Sequence[Mapping[str, Any]]) -> set:
    """Apply task ids a coach game was started from today (coach_sessions.day_task),
    ended or not."""
    ids = [t.get("id") for t in tasks if t.get("slot") == "play" and t.get("id")]
    if not ids:
        return set()
    rows = await db.coach_sessions.find({"user_id": user_id, "day_task.day": day, "day_task.id": {"$in": ids}},
                                        {"_id": 0, "day_task": 1}).to_list(None)
    return {r["day_task"]["id"] for r in rows if (r.get("day_task") or {}).get("id")}


def touched_ids(doc: Mapping[str, Any], started: Iterable[str] = ()) -> set:
    """The steps the student has touched today: never picked again."""
    session = doc.get("session") or {}
    ids = {t.get("id") for t in doc.get("tasks") or [] if t.get("done_at")}
    ids |= set(session.get("done") or []) | set(started)
    if session.get("activity"):
        ids.add(session["activity"])
    return {i for i in ids if i}


# What says why a row is on the card: a re-pick with the same id but another
# of these takes the fresh row (its words follow its reason).
REPICK_WHY = ("reason_code", "after", "retry", "lesson")
# The words of a lead's step that come from the objective (objective_task).
OBJECTIVE_WORD_KEYS = ("title", "text")


def merge_tasks(stored: Sequence[Mapping[str, Any]], fresh: Sequence[Mapping[str, Any]], keep: set,
                size: Optional[str]) -> List[Dict[str, Any]]:
    """Today's rows after a re-pick, slot by slot in build_tasks' order.

    A slot with a touched row keeps its stored rows. Otherwise the fresh pick
    takes it; a fresh pick with the stored row's id keeps the stored copy, and
    a slot the pickers leave empty now is dropped. A row in a slot the day did
    not have is added only while every touched row stays on the card."""
    by_slot: Dict[str, List[Mapping[str, Any]]] = {}
    for t in stored:
        by_slot.setdefault(t.get("slot"), []).append(t)
    fresh_by_slot = {t.get("slot"): t for t in fresh}
    slots = list(SLOT_ORDER) + [s for s in by_slot if s not in SLOT_ORDER]
    out: List[Dict[str, Any]] = []
    added: List[Dict[str, Any]] = []
    for slot in slots:
        mine = by_slot.get(slot) or []
        if any(t.get("id") in keep for t in mine) or slot not in SLOT_ORDER:
            out.extend(dict(t) for t in mine)
            continue
        pick = fresh_by_slot.get(slot)
        if not pick or any(t.get("id") == pick.get("id") for t in out):
            continue
        same = next((t for t in mine if t.get("id") == pick.get("id")), None)
        if same is not None and any(same.get(k) != pick.get(k) for k in REPICK_WHY):
            # The same position, but a new answer changed why it is here: the
            # new words, never the old ones (coordinator, 17 Dec).
            same = None
        row = dict(same) if same is not None else dict(pick)
        if same is not None and pick.get("reason_code") == "objective":
            # The lead's step says the objective in its words as they read
            # now (coaching_objective.away_from_board), not the copy made
            # when the day was built: R170, a cut title stayed on the card.
            for key in OBJECTIVE_WORD_KEYS:
                if key in pick:
                    row[key] = pick[key]
        # Whether it is the lead's step follows today's pick (shown never cuts it).
        row.pop("lead", None)
        if pick.get("lead"):
            row["lead"] = True
        out.append(row)
        if not mine:
            added.append(row)
    shown_n = SIZES.get(size, SIZES[DEFAULT_SIZE])

    def hidden() -> bool:
        return any(t.get("id") in keep for t in out[shown_n:])

    while added and hidden():
        out.remove(added.pop())
    return out


async def _repicked(db, user_id: str, doc: Dict[str, Any], file: Mapping[str, Any],
                    week_done: Mapping[str, Any], day: date, now: datetime, store: bool) -> Dict[str, Any]:
    """The stored day with its untouched steps picked again (see SLOT_ORDER).

    The pickers see the clock of the day's build, so the time alone never
    changes a step: only what happened does. The write is guarded on the
    rows and session it was read with, so a tick or a session call from
    another tab that lands in between is never lost: that open then shows
    the stored day, and the next open picks again."""
    stored = list(doc.get("tasks") or [])
    try:
        started = await _started_apply(db, user_id, doc["day"], stored)
        keep = touched_ids(doc, started)
        game = doc["plan_game"] if "plan_game" in doc else _USE_PREP
        built_at = _aware_time(doc.get("created_at")) or now
        _, game, plan, fresh = await _picks(db, user_id, file, week_done, day, built_at, game, write=store,
                                             shown=stored)
    except Exception:                                          # noqa: BLE001
        logger.exception("daily plan: re-pick failed for %s", user_id)
        return doc
    if plan is None:
        # The curriculum could not be read: keep the day rather than fall
        # back to the old ladder in the middle of it.
        return doc
    kept_new = next((t for t in stored if t.get("slot") == "new" and t.get("id") in keep), None)
    if kept_new and plan.get("stage") not in ("rules", "first_game"):
        # Apply follows the NEW the card keeps (a trap's practice game).
        fresh = [t for t in fresh if t.get("slot") != "play"] + [{**pick_play(file, kept_new), "slot": "play"}]
    tasks = merge_tasks(stored, fresh, keep, doc.get("size"))
    update: Dict[str, Any] = {}
    if tasks != stored:
        update["tasks"] = tasks
    # CONTRACT: coach memory reads daily_plans {user_id, day}.look_backs_due.
    looks = plan.get("look_backs_due") or []
    if looks != (doc.get("look_backs_due") or []):
        update["look_backs_due"] = looks
    if plan.get("stage") != doc.get("stage"):
        update["stage"] = plan.get("stage")
    if "plan_game" not in doc:
        update["plan_game"] = _slim_game(game)
    if not update:
        return doc
    if store:
        guard: Dict[str, Any] = {"user_id": user_id, "day": doc["day"], "tasks": stored}
        guard["session"] = doc["session"] if "session" in doc else {"$exists": False}
        res = await db[COLLECTION].update_one(guard, {"$set": update})
        if not getattr(res, "matched_count", 0):
            return await db[COLLECTION].find_one({"user_id": user_id, "day": doc["day"]}, {"_id": 0}) or doc
    return {**doc, **update}


async def today(db, user_id: str, tz_name: Optional[str], now: Optional[datetime] = None,
                store: bool = True, rows: bool = False) -> Dict[str, Any]:
    """Today's plan, made on the first call of the day, with fresh ticks, and the week.

    `store=False` (a super-admin's view-as) shows the day without writing it:
    the player's own first visit fixes his day, in his own time zone.

    `rows=True` adds `rows`: the day's whole task rows as this call left them
    (re-picked, ticked), for a page that needs more than `payload` keeps
    (home_three.day). Reading the stored row again instead showed what was
    there BEFORE this call, so a view-as missed the re-pick: R173, the lead's
    step still had its old cut title on Mohit's view."""
    from routes.home import coach_file_for
    from services import player_coach_file as pcf

    now = now or datetime.now(timezone.utc)
    tz = zone(tz_name)
    day = local_day(now, tz)
    file = await coach_file_for(user_id)
    if file.get("state") != "ready":
        return {"state": "building"}
    week_done = await pcf.week_activity(db, user_id, now=now)
    doc = await db[COLLECTION].find_one({"user_id": user_id, "day": day.isoformat()}, {"_id": 0})
    if doc:
        # The day is not built once: steps not yet started are picked again
        # on every open (living plan, coordinator 15 Dec).
        doc = await _repicked(db, user_id, doc, file, week_done, day, now, store)
    if not doc:
        history, game, plan, tasks = await _picks(db, user_id, file, week_done, day, now, write=store)
        doc = {"user_id": user_id, "day": day.isoformat(), "tz": str(getattr(tz, "key", DEFAULT_TZ)),
               "size": (history[0].get("size") if history else None) or DEFAULT_SIZE,
               "tasks": tasks, "plan_game": _slim_game(game), "created_at": now}
        if plan is not None:
            # CONTRACT: coach memory reads daily_plans {user_id, day}.look_backs_due
            # directly (feat/coach-memory-followup, 14 Dec). Renaming this field
            # or the `day` key breaks its look backs: tell that window first.
            doc["look_backs_due"] = plan.get("look_backs_due") or []
            if plan.get("stage"):
                doc["stage"] = plan["stage"]
        if store:
            await db[COLLECTION].update_one({"user_id": user_id, "day": doc["day"]}, {"$setOnInsert": doc}, upsert=True)
            doc = await db[COLLECTION].find_one({"user_id": user_id, "day": day.isoformat()}, {"_id": 0})
            # Tomorrow's teaching game is found now, off the request.
            if _needs_prep(doc, game):
                import asyncio

                task = asyncio.create_task(prepare_game(db, user_id, file.get("rating")))
                _prep_tasks.add(task)
                task.add_done_callback(_prep_tasks.discard)
    doc = await _without_variant_tasks(db, user_id, doc, file, week_done, store)
    attempts, clocks = await _proofs(db, user_id, doc["tasks"], day, tz)
    classes = await _class_proofs(db, user_id, doc["tasks"], day, tz)
    ended = await applied_games_ended(db, user_id, doc["day"], doc["tasks"])
    found = await find_attempts(db, user_id, doc["tasks"], day, tz)
    developed = await develop_answers(db, user_id, doc["tasks"], day, tz)
    finished = await lessons_finished(db, user_id, doc["tasks"], doc["day"], tz_name or doc.get("tz"))
    waiting = [t for t in doc["tasks"] if find_puzzle_id(t) and not t.get("done_at")]
    if apply_proofs(doc["tasks"], attempts, clocks, week_done, now, classes, ended, found, developed,
                    finished) and store:
        await db[COLLECTION].update_one({"user_id": user_id, "day": doc["day"]}, {"$set": {"tasks": doc["tasks"]}})
        # A guess made, so the plan's work moves on (pick_fix reads it).
        for t in waiting:
            if t.get("done_at") and t.get("step_key"):
                await pcf.record_activity(db, user_id, t["step_key"], "find", t.get("ref") or "", now=now)
    week = await db[COLLECTION].find({"user_id": user_id, "day": {"$in": [d.isoformat() for d in week_days(day)]}},
                                     {"_id": 0, "day": 1, "size": 1, "tasks": 1}).to_list(None)
    by_day = {w["day"]: w for w in week}
    by_day[doc["day"]] = doc
    out = payload(doc, [(d, day_state(by_day.get(d.isoformat()))) for d in week_days(day)], day)
    if rows:
        out["rows"] = [dict(t) for t in doc["tasks"]]
    return out


def payload(doc: Mapping[str, Any], week: Sequence[Tuple[date, str]], day: date) -> Dict[str, Any]:
    keep = ("id", "slot", "kind", "action", "title", "text", "url", "position", "count", "clock", "reason_code",
            "ticks", "lesson")
    tasks = [{**{k: t.get(k) for k in keep if t.get(k) is not None}, "done": bool(t.get("done_at"))}
             for t in map(served, shown(doc))]
    return {
        "state": "ready",
        "day": doc["day"],
        "size": doc.get("size") or DEFAULT_SIZE,
        "sizes": list(SIZES),
        "tasks": tasks,
        "all_done": bool(tasks) and all(t["done"] for t in tasks),
        # "rules": he is still learning how the pieces move (Home hides its
        # game and diagnostic buttons); "first_game"; or None.
        "stage": doc.get("stage"),
        "week": [{"day": d.isoformat(), "label": d.strftime("%a"), "state": s, "today": d == day} for d, s in week],
    }


async def tick(db, user_id: str, task_id: str, tz_name: Optional[str], now: Optional[datetime] = None) -> bool:
    """He opened a task that is done by opening (a game moment, a lesson, a
    position). Puzzle and game tasks tick only from their proof."""
    from services import player_coach_file as pcf

    now = now or datetime.now(timezone.utc)
    day = local_day(now, zone(tz_name)).isoformat()
    doc = await db[COLLECTION].find_one({"user_id": user_id, "day": day}, {"_id": 0, "tasks": 1})
    task = next((t for t in (doc or {}).get("tasks") or [] if t.get("id") == task_id), None)
    if not task or task.get("action") not in ("open", "play_position"):
        return False
    if find_puzzle_id(task):
        return False                     # done by a guess on the board (FIND_FIRST)
    if task.get("ticks") in (DEVELOP_TICKS, AI_LESSON_TICKS):
        return False                     # done by his answers, or by finishing the lesson
    if task.get("step_key") and task.get("plan_action"):
        await pcf.record_activity(db, user_id, task["step_key"], task["plan_action"], task.get("ref") or "", now=now)
    if not task.get("done_at"):
        # Only a task not yet done is matched, so a retry or a second tab
        # cannot move the time it was first done.
        await db[COLLECTION].update_one(
            {"user_id": user_id, "day": day,
             "tasks": {"$elemMatch": {"id": task_id, "done_at": None}}},
            {"$set": {"tasks.$.done_at": now}})
    return True


SESSION_TALK = "talk"          # home_three.activities: the conversation's row


async def set_session(db, user_id: str, activity: str, tz_name: Optional[str],
                      step: Optional[str] = None, done: Optional[str] = None,
                      now: Optional[datetime] = None) -> Optional[Dict[str, Any]]:
    """Where the student is in today's session (My Coach, scope piece 4).

    On the day plan's own document, so there is no new store:
    `session: {activity, step, done[], at}`. `done` is a set: the same step
    finished twice is in it once. Only today's task ids and the talk are
    accepted. None when there is no plan for today or the id is not in it."""
    now = now or datetime.now(timezone.utc)
    day = local_day(now, zone(tz_name)).isoformat()
    doc = await db[COLLECTION].find_one({"user_id": user_id, "day": day},
                                        {"_id": 0, "tasks.id": 1, "tasks.slot": 1, "tasks.action": 1,
                                         "tasks.position": 1, "tasks.plan_action": 1, "tasks.ref": 1,
                                         "tasks.url": 1})
    if not doc:
        return None
    tasks = {t.get("id"): t for t in doc.get("tasks") or [] if t.get("id")}
    known = set(tasks) | {SESSION_TALK}
    if activity not in known or (done and done not in known):
        return None
    if done and done != SESSION_TALK:
        row = tasks.get(done) or {}
        # Only what `tick` itself accepts is done by opening; a class, puzzles
        # and games are done from their proof, Apply when its game ends
        # (piece 6) and "Find the better move" from the guess (FIND_FIRST).
        # None of those is done by saying so.
        if row.get("action") not in ("open", "play_position") or _done_when_game_ends(row) \
                or find_puzzle_id(row):
            return None
    update: Dict[str, Any] = {"$set": {"session.activity": activity, "session.at": now}}
    if step:
        update["$set"]["session.step"] = str(step)[:60]
    else:
        update["$unset"] = {"session.step": ""}
    if done:
        update["$addToSet"] = {"session.done": done}
    await db[COLLECTION].update_one({"user_id": user_id, "day": day}, update)
    return await session_of(db, user_id, day)


def _done_when_game_ends(task: Mapping[str, Any]) -> bool:
    """The Apply rows home_three.apply_row marks `ticks: "game_end"`: the coach
    game, and the position from his games. Keep the two in step."""
    if task.get("slot") != "play":
        return False
    return (task.get("action") == "play_position" and bool(task.get("position"))) \
        or (task.get("id") == "play:coach" and task.get("action") == "open")


async def session_of(db, user_id: str, day: str) -> Dict[str, Any]:
    """Today's session as the page reads it: one indexed read."""
    doc = await db[COLLECTION].find_one({"user_id": user_id, "day": day}, {"_id": 0, "session": 1})
    s = (doc or {}).get("session") or {}
    return {"activity": s.get("activity"), "step": s.get("step"), "done": list(s.get("done") or [])}


async def set_size(db, user_id: str, size: str, tz_name: Optional[str], now: Optional[datetime] = None) -> bool:
    if size not in SIZES:
        return False
    now = now or datetime.now(timezone.utc)
    day = local_day(now, zone(tz_name)).isoformat()
    res = await db[COLLECTION].update_one({"user_id": user_id, "day": day}, {"$set": {"size": size}})
    return res.matched_count == 1
