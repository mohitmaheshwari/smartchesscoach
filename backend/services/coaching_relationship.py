"""What has happened between the coach and the student, topic by topic.

Scope: C:\\Users\\MIISCO\\chessguru_tasks\\COACH_MEMORY\\scope.md (approved by the
coordinator 14 Dec 2026). Mohit's brief: "a coach who remembers what has
happened between itself and the player, not simply a coach who remembers chess
statistics."

What this file adds, and only this:
  - `coaching_topics`: one document per (student, topic) holding the topic's
    id, pointers to the records that already exist, and a timestamped list of
    lifecycle events. No copy of an answer, a game, a move list or a score, and
    no judgement about the student.
  - the watchlist check: in games played since the advice, how many chances
    to use it were there, and were they handled or missed. Read off fields
    `move_observations` already stores; nothing here judges chess.
  - the rules that choose what Home talks about next.

Why not the coach file: `player_coach_files` is a cache rebuilt from games
after every analysed game, documented as safe to delete
(player_coach_file.py:5-7). "He answered", "he postponed it", "practice
started" cannot be rebuilt from games, so a rebuild would erase them. The
weekly plan keeps its own state collection for the same reason
(player_plan_week.py:5-8).

What it deliberately never does:
  - count the absence of chances as improvement. Zero chances is "no chance
    yet", whatever the number of games;
  - count a coach game, an unrated game, or anything found after a hint as
    independent;
  - claim that coaching caused a change. A verdict says what happened in the
    games, never why;
  - infer an event the student did not do. "seen" comes only from the page
    saying the conversation was on screen; "understood" is never written.

Pure functions take everything they need; the async ones read and write.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

COLLECTION = "coaching_topics"
# Events kept per topic. A topic that lives for months under daily use stays
# far below this; the cap only stops a runaway writer growing one document.
EVENTS_KEPT = 500
# Newest analysed games the watchlist reads per check. Bounded on purpose:
# the read is games -> move_observations by game id, never game_analyses.
WATCH_GAMES = 20

# --------------------------------------------------------------------------
# Decision numbers. STARTING PICKS, not measured thresholds: they decide what
# the coach says first and are to be tuned on real students (coordinator,
# 14 Dec). They are not a statistical claim and must not be quoted as one.
# --------------------------------------------------------------------------
# "Improving": since the advice, at least this many independent chances ...
IMPROVING_MIN_CHANCES = 3
# ... spread over at least this many games, most of them handled, and a
# smaller share handled before the advice on the same field.
IMPROVING_MIN_GAMES = 2
# "Resolved": at least this many independent chances handled since the
# advice ...
RESOLVED_MIN_HANDLED = 5
# ... across at least this many games ...
RESOLVED_MIN_GAMES = 3
# ... with none of the last this-many chances missed.
RESOLVED_CLEAN_LAST = 3
# A talk shown but not answered is carried on for this many days.
UNFINISHED_DAYS = 7
# Practice assigned and not done is offered again at most this often.
PRACTICE_NUDGE_DAYS = 3
# A pattern is a new concern only when it shows up in this many of the new
# games: one slip is not a weakness (Mohit, 10 Dec).
NEW_CONCERN_MIN_GAMES = 2
# The same method is not given a third time without an applied chance.
SAME_METHOD_LIMIT = 2

# --------------------------------------------------------------------------
# Vocabulary
# --------------------------------------------------------------------------
LEARNING_EVENTS = ("introduced", "practised_with_help", "shown_independently",
                   "recalled", "applied_in_game")
EVENT_TYPES = frozenset((
    "discovered", "selected", "presented", "seen", "responded", "discussed",
    "advice_given", "practice_assigned", "practice_started", "practice_completed",
    "skipped", "postponed", "dismissed", "monitoring", "reassessed", "applied",
    "repeated", "improving", "resolved", "reopened",
) + LEARNING_EVENTS)
# The only events a page may send. Every other event is written by the server
# inside the endpoint where the thing happened, so no page can record
# something that did not occur.
CLIENT_EVENTS = frozenset(("seen", "skipped", "postponed", "dismissed") + LEARNING_EVENTS)
# Events that move a topic's lifecycle state. The others (selected,
# responded, applied, ...) are history only.
STATE_EVENTS = frozenset((
    "discovered", "presented", "seen", "discussed", "practice_assigned",
    "practice_completed", "monitoring", "reassessed", "improving", "resolved",
    "reopened", "skipped", "postponed", "dismissed",
))
# A pointer to an existing record. Never the record.
REF_KINDS = frozenset(("reflection", "pwc_session", "pwc_decision",
                       "diagnostic_attempt", "solve_attempt", "learning_session",
                       "daily_task", "game_move", "lesson"))
PICKS = ("follow_up_applied", "follow_up_repeated", "objective_moment",
         "new_concern", "good_decision", "unfinished", "practice_waiting",
         "look_back", "teach_new")
METHODS = ("explain_idea", "own_game_positions", "play_out_the_line",
           "decision_talk", "training_game")
VERDICTS = ("no_chance", "applied", "repeated", "mixed", "improving", "resolved")

# Game-weakness topics use the keys the moments and the objective already use
# (progress_two.same_topic, coaching_objective.OBJECTIVE_TITLES). Lesson topics
# are "lesson:<curriculum id>", agreed with the curriculum window 14 Dec.
_TOPIC_RX = re.compile(r"^(?:[a-z0-9_]{1,60}|lesson:[a-z0-9_:\-]{1,120})$")
_SAME_AS = {"fork": "missed_tactic", "pin": "missed_tactic", "skewer": "missed_tactic",
            "missed_fork": "missed_tactic", "opponent_threats": "king_safety"}
_NOT_INDEPENDENT_PLATFORMS = ("coach", "chessguru")


def valid_topic(topic_key: Any) -> bool:
    return isinstance(topic_key, str) and bool(_TOPIC_RX.match(topic_key))


def same_topic(a: Any, b: Any) -> bool:
    one, two = str(a or ""), str(b or "")
    return bool(one) and bool(two) and _SAME_AS.get(one, one) == _SAME_AS.get(two, two)


def move_ref(game_id: Any, ply: Any) -> Dict[str, str]:
    return {"kind": "game_move", "id": f"{game_id}:{ply}"}


# --------------------------------------------------------------------------
# Events
# --------------------------------------------------------------------------
def make_event(event_type: str, at: datetime, surface: str, *,
               ref: Optional[Mapping[str, Any]] = None,
               assisted: Optional[bool] = None,
               games: Optional[Sequence[Any]] = None,
               counts: Optional[Mapping[str, Any]] = None,
               pick: Optional[str] = None,
               method: Optional[str] = None,
               answer: Optional[str] = None,
               concepts: Optional[Sequence[str]] = None) -> Dict[str, Any]:
    """One event, built from whitelisted keys only, so no free text, answer
    or score can ride along. Raises ValueError on anything outside the
    vocabulary: a bad event is a bug in the caller, not something to keep."""
    if event_type not in EVENT_TYPES:
        raise ValueError(f"unknown event type: {event_type!r}")
    if not isinstance(at, datetime):
        raise ValueError("at must be a datetime")
    surface = str(surface or "").strip()
    if not re.match(r"^[a-z0-9_]{1,40}$", surface):
        raise ValueError(f"bad surface: {surface!r}")
    ev: Dict[str, Any] = {"type": event_type, "at": at, "surface": surface}
    if ref is not None:
        kind, rid = str(ref.get("kind") or ""), str(ref.get("id") or "")
        if kind not in REF_KINDS or not rid or len(rid) > 200:
            raise ValueError(f"bad ref: {ref!r}")
        ev["ref"] = {"kind": kind, "id": rid}
    if assisted is not None:
        ev["assisted"] = bool(assisted)
    if games:
        ev["games"] = [str(g) for g in list(games)[:WATCH_GAMES]]
    if counts:
        ev["counts"] = {k: int(v) for k, v in counts.items()
                        if k in ("chances", "handled", "missed", "games") and isinstance(v, int)}
    if pick is not None:
        if pick not in PICKS:
            raise ValueError(f"bad pick: {pick!r}")
        ev["pick"] = pick
    if method is not None:
        if method not in METHODS:
            raise ValueError(f"bad method: {method!r}")
        ev["method"] = method
    if answer is not None:
        # The answer's CODE (Home 2's choice id), never the words. The words
        # stay in reflection_sessions, which `ref` points at.
        if not re.match(r"^[a-z_]{1,30}$", str(answer)):
            raise ValueError(f"bad answer code: {answer!r}")
        ev["answer"] = str(answer)
    if concepts:
        ev["concepts"] = [c for c in concepts if re.match(r"^CG-\d{2}-\d{2}$", str(c))][:20]
    return ev


def state_of(events: Sequence[Mapping[str, Any]]) -> Optional[str]:
    """The lifecycle state: the newest event that moves it."""
    for ev in reversed(list(events or [])):
        if ev.get("type") in STATE_EVENTS:
            return str(ev["type"])
    return None


def on_watchlist(doc: Optional[Mapping[str, Any]]) -> bool:
    """Watched from the advice until resolved or dismissed. A reopened topic
    is watched again."""
    if not doc or not doc.get("watch"):
        return False
    return state_of(doc.get("events") or []) not in ("resolved", "dismissed")


def _last(events: Sequence[Mapping[str, Any]], types: Iterable[str]) -> Optional[Mapping[str, Any]]:
    wanted = set(types)
    for ev in reversed(list(events or [])):
        if ev.get("type") in wanted:
            return ev
    return None


def discussed_moves(topics: Iterable[Mapping[str, Any]]) -> set:
    """(game_id, ply) of every move already talked through, on any topic."""
    out = set()
    for doc in topics or []:
        for ev in doc.get("events") or []:
            ref = ev.get("ref") or {}
            if ev.get("type") in ("responded", "discussed") and ref.get("kind") == "game_move":
                gid, _, ply = str(ref.get("id") or "").rpartition(":")
                if gid:
                    out.add((gid, _int_or_str(ply)))
    return out


def _int_or_str(v: Any) -> Any:
    try:
        return int(v)
    except (TypeError, ValueError):
        return v


# --------------------------------------------------------------------------
# Chances in games (the watchlist's evidence)
# --------------------------------------------------------------------------
_TACTIC_MOTIFS = ("mate_in_one", "free_material", "fork", "skewer")


def chance_outcome(topic_key: str, row: Mapping[str, Any]) -> Optional[str]:
    """"handled", "missed", or None when this move gave no chance for the
    topic. Read off stored, board-proved fields only:

      piece_safety            destination_safety_exact: eligible, outcome handled/miss
      king_safety / threats   responded_to_threat / ignored_opponent_threat (their
                              last move created a threat; the move answered it or not)
      missed_tactic           tactic_opportunity: a proved mate in one, free piece,
                              fork or skewer existed; taken or not
      fork / skewer           the same, that motif only

    Any other topic has no chance field and returns None: the watchlist then
    says it cannot count chances for it, which is never read as improvement.
    """
    key = str(topic_key or "")
    if key in ("fork", "missed_fork", "skewer"):
        motif = "skewer" if key == "skewer" else "fork"
        return _tactic_outcome(row, (motif,))
    key = _SAME_AS.get(key, key)
    if key == "piece_safety":
        fact = row.get("destination_safety_exact") or {}
        if not isinstance(fact, Mapping) or not fact.get("eligible"):
            return None
        outcome = fact.get("outcome")
        return "handled" if outcome == "handled" else "missed" if outcome == "miss" else None
    if key == "king_safety":
        if row.get("ignored_opponent_threat"):
            return "missed"
        if row.get("responded_to_threat"):
            return "handled"
        return None
    if key == "missed_tactic":
        return _tactic_outcome(row, _TACTIC_MOTIFS)
    return None


def _tactic_outcome(row: Mapping[str, Any], motifs: Sequence[str]) -> Optional[str]:
    opp = row.get("tactic_opportunity") or {}
    if not isinstance(opp, Mapping):
        return None
    eligible = [opp.get(m) for m in motifs
                if isinstance(opp.get(m), Mapping) and opp[m].get("eligible")]
    if not eligible:
        return None
    # `fires` = the chance existed and the move played was not one of the
    # proved winners. Any motif taken counts as handled.
    return "missed" if all(v.get("fires") for v in eligible) else "handled"


def chance_field_exists(topic_key: str) -> bool:
    key = str(topic_key or "")
    return key in ("fork", "missed_fork", "skewer") or \
        _SAME_AS.get(key, key) in ("piece_safety", "king_safety", "missed_tactic")


def independent_game(game: Mapping[str, Any]) -> bool:
    """A game the student played on his own: not against the coach, and not
    a game the platform marks unrated. Chess.com rows may carry no `rated`
    field; only an explicit False excludes a game."""
    if str(game.get("platform") or "").lower() in _NOT_INDEPENDENT_PLATFORMS:
        return False
    return game.get("rated") is not False


def chances(topic_key: str, games: Sequence[Mapping[str, Any]],
            rows: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Every chance for the topic in these games, oldest first. Only the
    student's own moves count; each carries whether its game was independent."""
    by_id = {str(g.get("game_id")): g for g in games or []}
    out: List[Tuple[Any, int, Dict[str, Any]]] = []
    for row in rows or []:
        game = by_id.get(str(row.get("game_id")))
        if not game:
            continue
        colour = game.get("user_color")
        if row.get("color") and colour and row.get("color") != colour:
            continue
        outcome = chance_outcome(topic_key, row)
        if not outcome:
            continue
        ply = row.get("ply") if row.get("ply") is not None else row.get("move_number")
        out.append((_when(game.get("played_at_utc") or game.get("played_at")), int(ply or 0), {
            "game_id": str(row.get("game_id")), "ply": ply, "outcome": outcome,
            "independent": independent_game(game),
        }))
    floor = datetime.min.replace(tzinfo=timezone.utc)
    out.sort(key=lambda t: (t[0] or floor, t[1]))
    return [c for _, _, c in out]


def _when(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str) and value:
        try:
            d = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
        except ValueError:
            return None
    return None


def judge(since: Sequence[Mapping[str, Any]],
          before: Sequence[Mapping[str, Any]] = ()) -> Dict[str, Any]:
    """What the games since the advice show. Independent chances only.

    no_chance  the games gave no chance: NOT improvement, whatever their number
    applied    every chance handled
    repeated   every chance missed
    mixed      some of each
    improving  enough chances over enough games, most handled, and a smaller
               share handled before the advice on the same field
    resolved   many handled over several games and none of the latest missed

    Says what happened, never why: no verdict claims the lesson caused it.
    """
    mine = [c for c in since or [] if c.get("independent")]
    handled = [c for c in mine if c.get("outcome") == "handled"]
    missed = [c for c in mine if c.get("outcome") == "missed"]
    games = {c.get("game_id") for c in mine}
    result: Dict[str, Any] = {
        "chances": len(mine), "handled": len(handled), "missed": len(missed),
        "games": len(games),
        "latest_applied": dict(handled[-1]) if handled else None,
        "latest_missed": dict(missed[-1]) if missed else None,
    }
    if not mine:
        result["verdict"] = "no_chance"
        return result

    last = mine[-RESOLVED_CLEAN_LAST:]
    if (len(handled) >= RESOLVED_MIN_HANDLED and len(games) >= RESOLVED_MIN_GAMES
            and len(last) == RESOLVED_CLEAN_LAST
            and all(c.get("outcome") == "handled" for c in last)):
        result["verdict"] = "resolved"
        return result

    then = [c for c in before or [] if c.get("independent")]
    share_now = len(handled) / len(mine)
    share_then = (sum(1 for c in then if c.get("outcome") == "handled") / len(then)) if then else None
    if (len(mine) >= IMPROVING_MIN_CHANCES and len(games) >= IMPROVING_MIN_GAMES
            and share_now > 0.5 and share_then is not None and share_then < share_now):
        result["verdict"] = "improving"
        return result

    result["verdict"] = "applied" if not missed else "repeated" if not handled else "mixed"
    return result


def events_for_verdict(verdict: Mapping[str, Any], state: Optional[str]) -> List[str]:
    """The lifecycle events one watchlist check writes. `reassessed` always,
    because the check ran; the rest only from what the games showed."""
    out = ["reassessed"]
    if verdict.get("handled"):
        out.append("applied")
    if verdict.get("missed"):
        out.append("repeated")
        if state == "resolved":
            out.append("reopened")
    if verdict.get("verdict") in ("improving", "resolved"):
        out.append(str(verdict["verdict"]))
    return out


# --------------------------------------------------------------------------
# Knowledge versus application, and changing the method
# --------------------------------------------------------------------------
def knows_but_not_applying(unassisted_correct: int, game_missed: int) -> bool:
    """Shown in practice or the diagnostic without help at least twice, and
    missed in real games at least twice: the coach asks why it was not seen,
    and does not teach the idea again (master §18)."""
    return unassisted_correct >= 2 and game_missed >= 2


def next_method(*, answer: Optional[str], unassisted_correct: int, practice_missed: int,
                game_missed: int, line_wrong: bool,
                methods_given: Sequence[str]) -> str:
    """The next way to teach this topic (master §35, §53). Two students with
    the same mistake get different ACTIVITIES, not different words.

      answered "I had a plan"           -> talk about the decision, then a game
      played out a wrong line           -> play the line out on the board
      knows it in puzzles, misses games -> own-game positions with no hint, then
                                           a training game; never more puzzles
      "I did not see it", or misses
      everywhere                        -> explain the idea on his own position

    A method already given SAME_METHOD_LIMIT times with no applied chance moves
    one step on, so the same lesson is never given a third time.
    """
    if line_wrong:
        choice = "play_out_the_line"
    elif answer == "plan":
        choice = "decision_talk"
    elif knows_but_not_applying(unassisted_correct, game_missed):
        choice = "own_game_positions"
    else:
        choice = "explain_idea"
    ladder = ("explain_idea", "own_game_positions", "training_game")
    while list(methods_given).count(choice) >= SAME_METHOD_LIMIT:
        if choice in ladder and ladder.index(choice) < len(ladder) - 1:
            choice = ladder[ladder.index(choice) + 1]
        elif choice != "training_game":
            choice = "training_game"
        else:
            break
    return choice


# --------------------------------------------------------------------------
# What Home talks about next
# --------------------------------------------------------------------------
def choose_next(*, now: datetime,
                topics: Sequence[Mapping[str, Any]],
                verdicts: Mapping[str, Mapping[str, Any]],
                new_games: int,
                objective_key: Optional[str] = None,
                moments: Sequence[Mapping[str, Any]] = (),
                good_decisions: Sequence[Mapping[str, Any]] = ()) -> Dict[str, Any]:
    """The rules of scope §3, in order. Pure.

    `verdicts`: the watchlist check per watched topic, over games new since its
    last check. `moments`: progress_two moments from the new analysed games
    (any game, not only the newest), each with game_id, ply and pattern.
    `good_decisions`: engine-checked good moves from the new games.

    Returns {"pick", "topic_key", "moment", "also", "reason"}. "teach_new"
    with no moment means: nothing new to discuss, offer today's NEW or LOOK
    BACK lesson. Nothing is invented to fill the gap.
    """
    by_key = {d.get("topic_key"): d for d in topics or []}
    talked = discussed_moves(topics)
    closed = {k for k, d in by_key.items()
              if state_of(d.get("events") or []) in ("dismissed",)}

    def fresh(m: Mapping[str, Any]) -> bool:
        return (str(m.get("game_id")), _int_or_str(m.get("ply"))) not in talked

    def out(pick: str, key: Optional[str], moment=None, also=None, **reason) -> Dict[str, Any]:
        return {"pick": pick, "topic_key": key, "moment": moment, "also": also, "reason": reason}

    if new_games > 0:
        # 1. Follow-up with new evidence. Good news first (master §34, §48);
        # the objective's topic first among equals.
        watched = [k for k in verdicts if on_watchlist(by_key.get(k))]
        watched.sort(key=lambda k: (not same_topic(k, objective_key), k))
        for key in watched:
            v = verdicts[key]
            if v.get("latest_applied") and fresh(v["latest_applied"]):
                also = v.get("latest_missed") if v.get("latest_missed") and fresh(v["latest_missed"]) else None
                return out("follow_up_applied", key, v["latest_applied"], also,
                           verdict=v.get("verdict"), chances=v.get("chances"),
                           handled=v.get("handled"), missed=v.get("missed"))
        for key in watched:
            v = verdicts[key]
            if v.get("latest_missed") and fresh(v["latest_missed"]):
                return out("follow_up_repeated", key, v["latest_missed"],
                           verdict=v.get("verdict"), chances=v.get("chances"),
                           handled=v.get("handled"), missed=v.get("missed"))

        live = [m for m in moments or [] if fresh(m)]
        # 2. The active objective's moment, from whichever new game has it.
        if objective_key:
            for m in live:
                if same_topic(m.get("pattern"), objective_key):
                    return out("objective_moment", objective_key, m)
        # 3. A new concern: the same pattern in several of the new games, not
        # already watched and not dismissed by the student.
        games_by_pattern: Dict[str, set] = {}
        for m in live:
            p = _SAME_AS.get(str(m.get("pattern") or ""), str(m.get("pattern") or ""))
            if p:
                games_by_pattern.setdefault(p, set()).add(str(m.get("game_id")))
        for m in live:
            p = _SAME_AS.get(str(m.get("pattern") or ""), str(m.get("pattern") or ""))
            if (p and len(games_by_pattern.get(p, ())) >= NEW_CONCERN_MIN_GAMES
                    and not on_watchlist(by_key.get(p)) and p not in closed):
                return out("new_concern", p, m, games=len(games_by_pattern[p]))
        # 4. A good decision.
        for g in good_decisions or []:
            if fresh(g):
                return out("good_decision", g.get("topic_key"), g)

    # 5. A talk shown and not answered, not postponed, recent.
    for key, doc in by_key.items():
        events = doc.get("events") or []
        shown = _last(events, ("presented",))
        if (not shown or (shown.get("ref") or {}).get("kind") != "game_move"
                or key in closed):
            continue
        after = [e for e in events if _when(e.get("at")) and _when(shown.get("at"))
                 and _when(e.get("at")) >= _when(shown.get("at"))]
        if any(e.get("type") in ("responded", "postponed", "skipped", "dismissed") for e in after):
            continue
        if now - (_when(shown.get("at")) or now) <= timedelta(days=UNFINISHED_DAYS):
            gid, _, ply = str(shown["ref"].get("id") or "").rpartition(":")
            return out("unfinished", key, {"game_id": gid, "ply": _int_or_str(ply)})
    # 6. Practice assigned and not done, offered at most every few days.
    for key, doc in by_key.items():
        events = doc.get("events") or []
        assigned = _last(events, ("practice_assigned",))
        if not assigned or key in closed:
            continue
        at = _when(assigned.get("at"))
        if any(e.get("type") == "practice_completed" and (_when(e.get("at")) or at) >= at for e in events):
            continue
        nudged = [e for e in events if e.get("type") == "selected" and e.get("pick") == "practice_waiting"
                  and now - (_when(e.get("at")) or now) < timedelta(days=PRACTICE_NUDGE_DAYS)]
        if not nudged:
            return out("practice_waiting", key, None, ref=assigned.get("ref"))
    # 7. LOOK BACK on a watched topic, else something new to learn.
    watched_now = sorted(k for k, d in by_key.items() if on_watchlist(d))
    if watched_now:
        return out("look_back", watched_now[0])
    return out("teach_new", None)


# --------------------------------------------------------------------------
# Reading and writing
# --------------------------------------------------------------------------
async def ensure_indexes(db) -> None:
    await db[COLLECTION].create_index([("user_id", 1), ("topic_key", 1)], unique=True)
    await db[COLLECTION].create_index([("user_id", 1), ("updated_at", -1)])


async def read_topics(db, user_id: str) -> List[Dict[str, Any]]:
    return await db[COLLECTION].find({"user_id": user_id}, {"_id": 0}).to_list(length=200)


async def record(db, user_id: str, topic_key: str, event_type: str, surface: str, *,
                 now: Optional[datetime] = None, **fields: Any) -> Optional[Dict[str, Any]]:
    """Append one event to the topic, creating the topic on first use.

    advice_given also starts the watch (and writes `monitoring`) when the
    topic is not already watched: from then on, new games are checked.
    Returns the event written, or None when the topic key is not valid.
    """
    if not user_id or not valid_topic(topic_key):
        return None
    now = now or datetime.now(timezone.utc)
    ev = make_event(event_type, now, surface, **fields)
    events = [ev]
    sets: Dict[str, Any] = {"updated_at": now}
    concepts = ev.pop("concepts", None)
    doc = await db[COLLECTION].find_one({"user_id": user_id, "topic_key": topic_key},
                                        {"_id": 0, "watch": 1, "events": {"$slice": -50}})
    if event_type in ("advice_given", "shown_independently", "applied_in_game") and not (doc or {}).get("watch"):
        events.append(make_event("monitoring", now, surface))
        sets["watch"] = {"since": now, "last_checked_game_at": None}
    if event_type == "reopened" and doc and doc.get("watch"):
        sets["watch.since"] = now
    new_state = state_of(list((doc or {}).get("events") or []) + events)
    if new_state:
        sets["state"] = new_state
    update: Dict[str, Any] = {
        "$push": {"events": {"$each": events, "$slice": -EVENTS_KEPT}},
        "$set": sets,
        "$setOnInsert": {"user_id": user_id, "topic_key": topic_key, "created_at": now},
    }
    link = ev.get("ref")
    add: Dict[str, Any] = {}
    if link and link.get("kind") != "game_move":
        # {kind, id} only, so the same record linked by two events is one link.
        add["links"] = {"kind": link["kind"], "id": link["id"]}
    if concepts:
        add["concepts"] = {"$each": concepts}
    if add:
        update["$addToSet"] = add
    await db[COLLECTION].update_one({"user_id": user_id, "topic_key": topic_key}, update, upsert=True)
    return ev
