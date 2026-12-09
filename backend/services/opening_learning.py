"""What the student has done about an opening objective, and whether it showed
up in a real game (T1 brief section 9).

Measured before building, 2026-12-09:
  * nothing in the app called POST /openings/{key}/progress, so finishing a
    lesson left no trace anywhere;
  * practice was recorded per OPENING, so reciting a Scotch main line marked
    every Scotch objective as done, including ones never practised;
  * only the bad half of a new game was read ("you did it again"). A game in
    which the student met the spot and chose well was never noticed.

No new store: the evidence lives on the student's own `user_opening_mastery`
row for that opening, in `objective_evidence.<id>`, beside the branch and
practice evidence already kept there.

Five states are kept apart and never blended:
  studied                  went through the lesson
  in_progress              tried to find the move, has not found it yet
  practised_assisted       found it with a hint or after a wrong try
  practised_independently  found it first time with no help, in practice
  applied_in_game          met the spot in a later real game and chose well
  still_recurring          met the spot in a later real game, same choice

Only the last two come from real games. None of them says "improved".
"""
from __future__ import annotations

import hashlib
import io
import logging
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Mapping, Optional

import chess
import chess.pgn

logger = logging.getLogger(__name__)

SNAPSHOT_FIELDS = ("key", "kind", "title", "player_color", "fen", "played_san",
                   "better_san", "lesson_key", "opening_name")
EVENTS = ("studied", "missed", "assisted", "independent")
# A later game is read only as far as the spot can be, plus transpositions.
EXTRA_PLIES = 8
NEW_GAMES_READ = 60
# The same bar the practice board uses for "a sound alternative".
SOUND_CP = 20
# The student has had this many goes at the same step; offering it a further
# time is the repetition Mohit's brief forbids, so something else comes first.
STUCK_AFTER = 2

# Finding a move minutes after being shown it is remembering, not finding.
SAME_SITTING = timedelta(hours=1)

STATUS_TEXT = {
    "in_progress": "You tried this one. You have not found the move yet.",
    "studied": "You went through this lesson. Next, find the move yourself.",
    "practised_assisted": "You found the move with help. Next, try it with no help.",
    "practised_independently": "You found the move with no help. Now I watch your new games.",
    "applied_in_game": "This spot came up in a new game. You chose a good move.",
    "still_recurring": "This spot came up in a new game. You made the same choice.",
}
BUCKETS = {
    "studied": "studied", "in_progress": "studied",
    "practised_assisted": "practised_with_help",
    "practised_independently": "practised_alone",
    "applied_in_game": "used_in_games",
    "still_recurring": "still_happening",
}
BUCKET_NAMES = ("studied", "practised_with_help", "practised_alone",
                "used_in_games", "still_happening")


def evidence_id(objective_key: str) -> str:
    """A Mongo-safe field name: objective keys contain spaces, dots and colons."""
    return hashlib.sha1(str(objective_key).encode("utf-8")).hexdigest()[:16]


def _dt(value: Any) -> Optional[datetime]:
    if isinstance(value, str) and value:
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    if not isinstance(value, datetime):
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _pos(fen: str) -> str:
    return " ".join(str(fen or "").split()[:4])


def _uci(fen: str, san: str) -> Optional[str]:
    try:
        return chess.Board(fen).parse_san(str(san)).uci()
    except Exception:
        return None


# ── writing ─────────────────────────────────────────────────────────────────

def snapshot(obj: Mapping[str, Any], title: Optional[str] = None) -> Dict[str, Any]:
    """What must be kept so a later game can still be checked after the
    objective has dropped out of the live list."""
    fam = obj.get("family") or {}
    snap = {k: obj.get(k) for k in SNAPSHOT_FIELDS}
    snap["lesson_key"] = obj.get("lesson_key") or fam.get("lesson_key")
    snap["opening_name"] = obj.get("opening_name") or fam.get("name")
    snap["title"] = title or obj.get("title")
    return {k: v for k, v in snap.items() if v}


async def record_objective_evidence(db, user_id: str, opening_key: str,
                                    snap: Mapping[str, Any], event: str,
                                    now: Optional[datetime] = None) -> bool:
    """One thing the student did about one objective. Never awards mastery."""
    if event not in EVENTS or not snap.get("key"):
        return False
    now = now or datetime.now(timezone.utc)
    base = f"objective_evidence.{evidence_id(snap['key'])}"
    await db.user_opening_mastery.update_one(
        {"user_id": user_id, "opening_key": opening_key},
        {
            "$set": {**{f"{base}.{k}": v for k, v in snap.items()},
                     f"{base}.last_{event}": now, f"{base}.last_at": now},
            "$min": {f"{base}.first_at": now},
            "$inc": {f"{base}.{event}": 1},
            "$setOnInsert": {"phase": "introduction", "games_played": 0},
        },
        upsert=True,
    )
    return True


async def answer_was_just_shown(db, user_id: str, opening_key: str, objective_key: str,
                                now: Optional[datetime] = None) -> bool:
    """Did the student see this move in the lesson, or in a helped try, in
    the same sitting? Then finding it now is not finding it alone."""
    row = await db.user_opening_mastery.find_one(
        {"user_id": user_id, "opening_key": opening_key},
        {"_id": 0, "objective_evidence": 1}) or {}
    ev = (row.get("objective_evidence") or {}).get(evidence_id(objective_key)) or {}
    now = now or datetime.now(timezone.utc)
    shown = [_dt(ev.get(f"last_{e}")) for e in ("studied", "missed", "assisted")]
    return any(d and now - d < SAME_SITTING for d in shown)


# ── reading ─────────────────────────────────────────────────────────────────

def evidence_by_objective(mastery_rows: Iterable[Mapping[str, Any]]) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    for row in mastery_rows or []:
        stored = row.get("objective_evidence")
        for ev in (stored.values() if isinstance(stored, Mapping) else ()):
            if isinstance(ev, Mapping) and ev.get("key") and _dt(ev.get("first_at")):
                out[ev["key"]] = {**ev, "opening_key": row.get("opening_key")}
    return out


def _played_at(pgn: Optional[str], target: str, plies: int) -> Optional[str]:
    """The move the game made at `target`, as UCI, or None if never reached."""
    if not pgn:
        return None
    try:
        game = chess.pgn.read_game(io.StringIO(pgn))
    except Exception:
        return None
    if game is None or game.headers.get("FEN"):
        return None
    board = game.board()
    for i, move in enumerate(game.mainline_moves()):
        if i > plies:
            break
        if _pos(board.fen()) == target:
            return move.uci()
        board.push(move)
    return None


async def new_game_checks(db, user_id: str, evidence: Mapping[str, Mapping[str, Any]],
                          games: Iterable[Mapping[str, Any]],
                          game_date: Mapping[str, Any]) -> Dict[str, List[Dict[str, Any]]]:
    """objective key -> what happened each time the spot came up in a real
    game played after the student first worked on it, oldest first.

    Reads PGNs by id only for games after the first touch, so a student who
    has studied nothing costs nothing.
    """
    out: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    tracked = [e for e in evidence.values() if e.get("fen") and e.get("better_san")]
    if not tracked:
        return out
    start = min(_dt(e["first_at"]) for e in tracked)
    later = [g for g in games
             if g.get("game_id") and game_date.get(g["game_id"]) and game_date[g["game_id"]] > start]
    later = later[:NEW_GAMES_READ]
    if not later:
        return out
    pgns: Dict[str, str] = {}
    async for g in db.games.find(
            {"user_id": user_id, "game_id": {"$in": [g["game_id"] for g in later]}},
            {"_id": 0, "game_id": 1, "pgn": 1}):
        pgns[g["game_id"]] = g.get("pgn")
    unsure: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for ev in tracked:
        fen, first = ev["fen"], _dt(ev["first_at"])
        target = _pos(fen)
        plies = int(fen.split()[5]) * 2 + EXTRA_PLIES if len(fen.split()) >= 6 else 40
        better, same = _uci(fen, ev["better_san"]), _uci(fen, ev.get("played_san"))
        for g in later:
            gid = g["game_id"]
            if g.get("user_color") != ev.get("player_color") or game_date[gid] <= first:
                continue
            mv = _played_at(pgns.get(gid), target, plies)
            if mv is None:
                continue
            hit = {"game_id": gid, "when": game_date[gid],
                   "move_number": int(fen.split()[5]) if len(fen.split()) >= 6 else None,
                   "fen": fen,
                   "event": ("chose_better" if mv == better else
                             "same_decision_again" if mv == same else "other_move")}
            out[ev["key"]].append(hit)
            if hit["event"] == "other_move":
                unsure[gid].append(hit)
    # A third move is only called good when our own analysis of that game
    # measured it as sound. Otherwise nothing is claimed about it.
    if unsure:
        from services.opening_coach import _engine_rows
        rows = await _engine_rows(db, sorted(unsure))
        for gid, hits in unsure.items():
            for hit in hits:
                row = (rows.get(gid) or {}).get(_pos(hit["fen"])) or {}
                cp = row.get("cp_loss")
                if isinstance(cp, (int, float)) and not row.get("is_opponent_move") and 0 <= cp <= SOUND_CP:
                    hit["event"] = "chose_better"
    for hits in out.values():
        hits.sort(key=lambda h: h["when"])
    return out


def state_of(ev: Optional[Mapping[str, Any]],
             checks: Iterable[Mapping[str, Any]] = ()) -> str:
    """Where the student is on one objective, from dated facts only."""
    if not ev or not _dt(ev.get("first_at")):
        return "new"
    first = _dt(ev["first_at"])
    told = sorted((h for h in checks if h.get("when") and h["when"] > first
                   and h.get("event") in ("chose_better", "same_decision_again")),
                  key=lambda h: h["when"])
    since = first
    if told:
        if told[-1]["event"] == "chose_better":
            return "applied_in_game"
        since = told[-1]["when"]
        if (_dt(ev.get("last_at")) or first) <= since:
            return "still_recurring"
    # Work done before the student last repeated the choice is answered by
    # that game; only what came after it counts now.
    def after(event: str) -> Optional[datetime]:
        d = _dt(ev.get(f"last_{event}"))
        return d if d and (not told or d > since) else None
    if after("independent"):
        return "practised_independently"
    if after("assisted"):
        return "practised_assisted"
    if after("missed"):
        return "in_progress"
    return "studied" if after("studied") else "still_recurring" if told else "studied"


def is_stuck(ev: Optional[Mapping[str, Any]], status: str) -> bool:
    """The same step has been offered and done several times already."""
    if not ev:
        return False
    if status == "practised_assisted":
        return int(ev.get("assisted") or 0) >= STUCK_AFTER
    if status == "studied":
        return int(ev.get("studied") or 0) >= STUCK_AFTER
    if status == "in_progress":
        return int(ev.get("missed") or 0) >= STUCK_AFTER * 2
    return False


def build_learning(evidence: Mapping[str, Mapping[str, Any]],
                   checks: Mapping[str, List[Mapping[str, Any]]]) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    for key, ev in evidence.items():
        hits = checks.get(key) or []
        out[key] = {"evidence": ev, "checks": hits, "status": state_of(ev, hits)}
    return out


def public_learning(learning: Mapping[str, Mapping[str, Any]]) -> Dict[str, Any]:
    """The learning history Home and Progress read. Plain words, no numbers
    in the words; the counts are there for layout, not for a sentence."""
    from urllib.parse import quote
    items: List[Dict[str, Any]] = []
    summary = {b: 0 for b in BUCKET_NAMES}
    for key, entry in learning.items():
        ev, hits, status = entry["evidence"], entry["checks"], entry["status"]
        if ev.get("virtual"):
            continue
        summary[BUCKETS[status]] += 1
        counts = {e: int(ev.get(e) or 0) for e in EVENTS}
        latest = hits[-1] if hits else None
        lesson = ev.get("lesson_key")
        items.append({
            "objective_key": key,
            "title": ev.get("title"),
            "lesson_key": lesson,
            "opening_name": ev.get("opening_name"),
            "player_color": ev.get("player_color"),
            "status": status,
            "bucket": BUCKETS[status],
            "text": STATUS_TEXT[status],
            "done": counts,
            "first_at": _dt(ev["first_at"]).isoformat(),
            "last_at": (_dt(ev.get("last_at")) or _dt(ev["first_at"])).isoformat(),
            "new_games": {
                "came_up": len(hits),
                "chose_better": sum(h["event"] == "chose_better" for h in hits),
                "same_choice": sum(h["event"] == "same_decision_again" for h in hits),
            },
            "latest_game": None if latest is None else {
                "game_id": latest["game_id"], "event": latest["event"],
                "date": latest["when"].date().isoformat(),
                "href": f"/game/{latest['game_id']}?move={latest['move_number']}"},
            "href": (f"/openings/{lesson}?player_color={ev.get('player_color')}"
                     f"&objective={quote(key, safe='')}") if lesson else None,
        })
    items.sort(key=lambda i: i["last_at"], reverse=True)
    return {"summary": summary, "objectives": items}


async def opening_learning(db, user_id: str) -> Dict[str, Any]:
    """The light read for Home and Progress: the stored history plus a check
    of the games played since. No recommendation, no analysis documents."""
    from services.opening_coach import GAMES_READ, _game_date

    rows = await db.user_opening_mastery.find(
        {"user_id": user_id},
        {"_id": 0, "opening_key": 1, "objective_evidence": 1,
         "last_viewed": 1, "last_practice_evidence": 1}).to_list(200)
    evidence = evidence_by_objective(rows)
    checks: Dict[str, List[Dict[str, Any]]] = {}
    if evidence:
        games = await db.games.find(
            {"user_id": user_id, "platform": {"$ne": "coach"}},
            {"_id": 0, "game_id": 1, "user_color": 1, "played_at_utc": 1,
             "date_played_iso": 1, "imported_at": 1},
        ).sort("played_at_utc", -1).limit(GAMES_READ).to_list(GAMES_READ)
        dates = {g.get("game_id"): _dt(_game_date(g)) for g in games}
        checks = await new_game_checks(db, user_id, evidence, games, dates)
    out = public_learning(build_learning(evidence, checks))
    out["last_activity"] = last_activity(rows)
    return out


def last_activity(rows: Iterable[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    """The most recent opening work, said as what it was."""
    last = None
    for row in rows or []:
        practice = row.get("last_practice_evidence") or {}
        options = [(_dt(row.get("last_viewed")), "studied"),
                   (_dt(practice.get("recorded_at")),
                    "practised_alone" if str(practice.get("status")) == "independent_practice"
                    else "practised_with_help")]
        for when, kind in options:
            if when and (last is None or when > last["when"]):
                last = {"when": when, "lesson_key": row.get("opening_key"), "kind": kind}
    return {**last, "when": last["when"].isoformat()} if last else None
