"""What the review page receives from a watch_sessions row.

Only stops whose every check passed are sent. Held stops, the facts packets,
the check results and the cost stay on the server.
"""
from __future__ import annotations

from typing import Any, Dict, List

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
    return {k: v for k, v in out.items() if k in LINE_KEYS}


def public_stop(stop: Dict[str, Any]) -> Dict[str, Any]:
    lines = _lines(stop)
    script = stop.get("script") or {}
    beats: List[Dict[str, Any]] = []
    for b in script.get("beats") or []:
        board = b.get("board")
        line = lines.get(board)
        upto = int(b.get("upto") or 0)
        beats.append({"say": b.get("say", ""), "board": board if line else "position",
                      "upto": max(0, min(upto, len(line["moves"]))) if line else 0})
    out = {"ply": stop["ply"], "move_number": stop["move_number"], "fen": stop["fen"],
           "mover": stop["mover"], "is_user": stop["is_user"], "kinds": stop.get("kinds") or [],
           "lines": lines, "beats": beats, "remember": script.get("remember", "")}
    if stop.get("known_trap"):
        out["trap_name"] = stop["known_trap"]["name"]
    return out


def partial_session(prepared: Dict[str, Any]) -> Dict[str, Any]:
    """A prepared game the viewer can start watching before all its words are written.

    The stops written so far, and the move the board must wait at: the first stop whose
    words are not ready. The game plays up to there meanwhile."""
    stops = prepared.get("stops") or []
    written = prepared.get("written") or []
    left = stops[len(written):]
    out = public_session({**prepared, "stops": written})
    out["partial"] = True
    out["next_ply"] = left[0]["ply"] if left else None
    return out


def public_session(doc: Dict[str, Any]) -> Dict[str, Any]:
    stops = [public_stop(s) for s in doc.get("stops") or [] if s.get("status") == "passed"]
    op = doc.get("opening") or {}
    ttk = doc.get("trap_to_know") or None
    return {"game_id": doc["game_id"], "user_color": doc.get("user_color"),
            "moves": list(doc.get("moves_uci") or []), "stops": stops,
            "opening": op.get("name"),
            "opening_note": doc.get("opening_note") or None,
            "trap_to_know": ({"name": ttk["name"], "family": ttk.get("family"), "moves": list(ttk["moves"]),
                              "setup_plies": ttk["setup_plies"]} if ttk else None)}
