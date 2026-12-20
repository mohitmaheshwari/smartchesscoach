"""What the review page receives from a watch_sessions row.

Only stops whose every check passed, and whose moves the board can play
(board_steps), are sent. Held stops, the facts packets,
the check results and the cost stay on the server.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List

from services.watch_session.board_steps import Unplayable, board_steps

logger = logging.getLogger(__name__)

LINE_KEYS = ("played", "your_level", "your_level_2", "stronger", "trap", "book", "known_trap", "looks_free", "best")


def _lines(stop: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    for b in stop.get("branches") or []:
        line = {"san": b["san"], "moves": list(b["line_san"]), "happened": bool(b.get("happened"))}
        for key in [b["label"]] + list(b.get("also") or []):
            out[key] = line
    t = stop.get("trap")
    if t:
        out["trap"] = {"san": t["line_san"][0], "moves": list(t["line_san"]), "happened": False}
    out = {k: v for k, v in out.items() if k in LINE_KEYS}
    # When the played line is the punishment that was missed, what really came next is
    # only the game's own reply: the words tell both, so the board has both.
    for b in stop.get("branches") or []:
        if b.get("missed") and b.get("game_reply_san"):
            real = list(b.get("game_line_san") or [b["san"], b["game_reply_san"]])
            out["game"] = {"san": real[0], "moves": real, "happened": True}
    return out


def public_stop(stop: Dict[str, Any]) -> Dict[str, Any]:
    """One stop as the page receives it. `unplayable` (a reason) is set instead of the board
    steps when the board cannot play what the words say; public_session drops those."""
    lines = _lines(stop)
    script = stop.get("script") or {}
    out = {"ply": stop["ply"], "move_number": stop["move_number"], "fen": stop["fen"],
           "mover": stop["mover"], "is_user": stop["is_user"], "kinds": stop.get("kinds") or [],
           "lines": lines, "beats": [], "remember": script.get("remember", "")}
    # A saved Remember line that teaches a move its own lines do not back is left out; the stop
    # itself stays (lesson_checks.py). Written before the check existed, it cannot be rewritten here.
    from services.watch_session.lesson_checks import remember_problems
    if out["remember"] and remember_problems(script, stop):
        out["remember"] = ""
    # No habit proved here: no Remember line (writer.finish_script; re-rate 18 Dec).
    from services.watch_session.writer import finish_script
    out["remember"] = finish_script({"remember": out["remember"]}, stop)["remember"]
    try:
        out["beats"] = board_steps(stop["fen"], lines, script.get("beats") or [])
    except Unplayable as exc:
        out["unplayable"] = str(exc)
    if stop.get("known_trap"):
        out["trap_name"] = stop["known_trap"]["name"]
    return out


# A stop left out is logged once per process, so the server log counts them:
#   docker logs <backend> | grep watch_stop_dropped
_logged: set = set()


def _log_dropped(game_id: Any, version: Any, ply: Any, reason: str, n: int, total: int) -> None:
    key = (game_id, version, ply)
    if key in _logged:
        return
    if len(_logged) > 20000:
        _logged.clear()
    _logged.add(key)
    logger.warning("watch_stop_dropped game=%s ply=%s dropped=%s of=%s reason=%s", game_id, ply, n, total, reason)


def _screen(doc: Dict[str, Any], start: bool = True) -> tuple:
    """(the stops a student can see now, the plies of stops still being checked).

    A stop saved before a check existed is checked again here, so a false chess claim already
    in the database never reaches the page (false_claims.py, 18 Dec: 9 of 120 shown stops,
    every one passed by the Sonnet checker). The whole stop is held: its beats lean on each other.
    An old stop whose line may stop inside a trade waits for the engine (trade_check.py, R155):
    held until the check passes. start=False never starts a check."""
    from services.watch_session import trade_check
    from services.watch_session.false_claims import false_claims
    from services.watch_session.same_piece import say_who_gets_nothing

    passed, pending = [], []
    total = len(doc.get("stops") or [])
    for s in doc.get("stops") or []:
        if s.get("status") != "passed":
            continue
        state, s = trade_check.verdict(doc, s, start=start)
        if state == trade_check.PENDING:
            pending.append(s.get("ply"))
            continue
        if state != trade_check.PASS:
            _log_dropped(doc.get("game_id"), doc.get("created_at"), s.get("ply"), "trade_check", 1, total)
            continue
        # "your opponent gets nothing back" about what they took: put right, not dropped (20 Dec).
        s = {**s, "script": say_who_gets_nothing(s.get("script") or {}, s)}
        wrong = false_claims(s["script"], s)
        if wrong:
            _log_dropped(doc.get("game_id"), doc.get("created_at"), s.get("ply"), wrong[0]["check"], 1, total)
            continue
        passed.append(s)
    stops = [public_stop(s) for s in passed]
    bad = [s for s in stops if s.get("unplayable")]
    for s in bad:
        _log_dropped(doc.get("game_id"), doc.get("created_at"), s["ply"], s["unplayable"], len(bad), len(stops))
    return [s for s in stops if not s.get("unplayable")], pending


def playable_stops(doc: Dict[str, Any], start: bool = True) -> List[Dict[str, Any]]:
    """The stops of a session whose words passed and whose moves the board can play."""
    return _screen(doc, start)[0]


# What shown_count needs of a watch_sessions row (the facts packets stay in the database).
COUNT_FIELDS = {"_id": 0, "game_id": 1, "created_at": 1, "stops.ply": 1, "stops.move_number": 1, "stops.fen": 1,
                "stops.mover": 1, "stops.is_user": 1, "stops.kinds": 1, "stops.status": 1, "stops.script": 1,
                "stops.trap.line_san": 1, "stops.branches.label": 1, "stops.branches.also": 1,
                "stops.branches.san": 1, "stops.branches.line_san": 1, "stops.branches.happened": 1,
                "stops.branches.missed": 1, "stops.branches.game_reply_san": 1, "stops.branches.game_line_san": 1,
                # read by false_claims at serve time
                "stops.branches.cp_at_end_for_mover": 1, "stops.branches.takes_back_on": 1,
                "stops.branches.material_for_mover": 1, "stops.branches.ends_in_mate": 1,
                "stops.branches.game_reply_missed": 1, "stops.branches.trade_done": 1}
_counts: Dict[Any, int] = {}


def known_count(doc: Dict[str, Any]) -> Any:
    """How many stops of this saved lesson are shown, when it has been worked out before."""
    return _counts.get((doc.get("game_id"), doc.get("created_at")))


def shown_count(doc: Dict[str, Any]) -> int:
    """How many stops of a saved lesson a student really sees. A lesson never changes once
    saved (a remade one has a new created_at), so each is worked out once per process."""
    if len(_counts) > 20000:
        _counts.clear()
    # A stop still waiting for its trade check counts as shown (most pass), and the count is
    # not kept until every check is done. Counting never starts a check.
    stops, pending = _screen(doc, start=False)
    n = len(stops) + len(pending)
    if not pending:
        _counts[(doc.get("game_id"), doc.get("created_at"))] = n
    return n


def with_steps(session: Dict[str, Any]) -> Dict[str, Any]:
    """A session saved in the public shape (a master game), with its board steps."""
    stops = []
    for s in session.get("stops") or []:
        try:
            stops.append({**s, "beats": board_steps(s["fen"], s.get("lines") or {}, s.get("beats") or [])})
        except Unplayable as exc:
            _log_dropped(session.get("game_id"), None, s.get("ply"), str(exc), 1, len(session["stops"]))
    return {**session, "stops": stops}


def more_moments(doc: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The viewer's own moves the topic limit left out (picker.teach_once), grouped by topic,
    so the end of the game says the idea came up again and nothing that happened is hidden."""
    from services.watch_session.picker import TOPIC_WORDS
    out: Dict[str, Dict[str, Any]] = {}
    for d in doc.get("dropped") or []:
        t = d.get("topic")
        if t in TOPIC_WORDS and d.get("is_user") and d.get("move_number"):
            g = out.setdefault(t, {"topic": t, "words": TOPIC_WORDS[t], "moves": []})
            if d["move_number"] not in g["moves"]:
                g["moves"].append(d["move_number"])
    return [{**g, "moves": sorted(g["moves"])} for g in out.values()]


def partial_session(part: Dict[str, Any]) -> Dict[str, Any]:
    """A game the student can start to watch while its later stops are still being written:
    the stops written so far, and the move the board must wait at (next_ply)."""
    out = public_session(part)
    plies = [p for p in (out.get("next_ply"), part.get("next_ply")) if p is not None]
    return {**out, "partial": True, "next_ply": min(plies) if plies else None}


def public_session(doc: Dict[str, Any]) -> Dict[str, Any]:
    stops, pending = _screen(doc)
    op = doc.get("opening") or {}
    ttk = doc.get("trap_to_know") or None
    out = {"game_id": doc["game_id"], "user_color": doc.get("user_color"),
            "moves": list(doc.get("moves_uci") or []), "stops": stops,
            "opening": op.get("name"),
            "opening_note": doc.get("opening_note") or None,
            "more_moments": more_moments(doc),
            "trap_to_know": ({"name": ttk["name"], "family": ttk.get("family"), "moves": list(ttk["moves"]),
                              "setup_plies": ttk["setup_plies"]} if ttk else None)}
    if pending:
        # Stops still being checked: the board waits at the first one, as it does for a stop
        # the coach is still writing (partial_session), and the page asks again.
        first = min(pending)
        out["stops"] = [s for s in stops if s["ply"] < first]
        out.update({"partial": True, "next_ply": first})
    return out
