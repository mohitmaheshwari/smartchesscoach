"""The habit to teach at a Watch stop, from the reason the board proves.

The Remember line was the commonest weak spot in the 18 Dec rating (41 of
120 shown stops): it was built from whatever move the script named. This
builds the habit from the stop's PROVED reason instead -- the same reasons
the packet already gives ("why X cost something", lines.cost_reasons) -- and
hands it to the writer as a fact, so the model writes English around a
habit the board backs, never a habit of its own.

One habit, chosen in this order: the move allows mate; it lets the other
side play a fork, skewer or trap; it loses more than it gets (and what
takes); the better move has a tactic the played move gave up; the better
move simply wins more. None when nothing is proved: then the Remember line
says only which move was stronger.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from services.watch_session.lines import cost_reasons

_LOST = re.compile(r"lose ([a-z, ]+?) to ([^,]+), and get")


LEVEL = 50          # writer.LEVEL
SOON = 5            # plies: "it allows X" only when X is this close to the move
VALUE = {"pawn": 1, "knight": 3, "bishop": 3, "rook": 5, "queen": 9, "king": 0}


def _ply_of(line: Dict[str, Any], san: str) -> int:
    bare = san.rstrip("+#")
    for i, m in enumerate(line.get("line_san") or []):
        if m.rstrip("+#") == bare:
            return i
    return 99


def _listed(names: List[str]) -> str:
    """["rook", "rook", "pawn"] -> "two rooks and a pawn"."""
    if not names:
        return "nothing"
    counts: Dict[str, int] = {}
    for n in names:
        counts[n] = counts.get(n, 0) + 1
    num = {2: "two", 3: "three", 4: "four"}
    words = [f"{num.get(k, 'several')} {n}s" if k > 1 else f"a {n}" for n, k in counts.items()]
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def _who(is_user: bool) -> str:
    return "you" if is_user else "your opponent"


def _pick(reasons: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    def rank(r: Dict[str, Any]) -> int:
        why = r["why"]
        if why.startswith("it allows mate"):
            return 0
        if why.startswith("it lets "):
            return 1
        if " lose more than " in why:
            return 2
        if " instead leads to " in why or re.search(r" instead (?:is a|takes a free)", why):
            return 3
        return 4
    return min(reasons, key=rank) if reasons else None


def _end(line: Optional[Dict[str, Any]]) -> Optional[float]:
    v = (line or {}).get("cp_at_end_for_mover")
    return v if isinstance(v, (int, float)) else None


def _not_taken_back(stop, bad, better, mover_is_user) -> Optional[Dict[str, Any]]:
    """C (18 Dec): the move before the stop captured, the better move takes back, the played one
    does not. Counted from before that capture, the piece standing there is what the played move
    gives up -- which material counted from the stop cannot see."""
    import chess
    sq = (better or {}).get("takes_back_on")
    if not sq or bad.get("takes_back_on") == sq or bad.get("label") == "looks_free":
        return None                       # a looks-free stop teaches why the capture fails, not this
    try:
        board = chess.Board(stop["fen"])
        piece = board.piece_at(chess.parse_square(sq))
        steps = []
        b = board.copy()
        for san in bad["line_san"][:3]:
            mv = b.parse_san(san)
            steps.append(mv)
            b.push(mv)
    except Exception:  # noqa: BLE001
        return None
    if piece is None or any(m.to_square == chess.parse_square(sq) for m in steps[0::2]):
        return None                       # the played line takes back there too, a move later
    b_end, g_end = _end(better), _end(bad)
    if b_end is None or g_end is None or b_end <= g_end:
        return None                       # taking back must really be better on the board
    name = {1: "pawn", 2: "knight", 3: "bishop", 4: "rook", 5: "queen"}.get(piece.piece_type, "piece")
    if mover_is_user:
        text = (f"When they take one of your pieces, look at taking back first: here {better['san']} takes back "
                f"the {name} on {sq}.")
    else:
        text = (f"After you take, check whether they take back: here after {bad['san']} your {name} on {sq} "
                f"stays, and you keep what it took.")
    return {"habit": text, "move": better["san"], "reason": f"{bad['san']} does not take back on {sq}"}


def _loose_pawn(stop, bad, better) -> Optional[Dict[str, Any]]:
    """D (18 Dec): their better move wins one of the viewer's pawns, the line keeps it, and it
    ends better for them than what they played. A pawn is not a "free piece" for the puzzle
    prover (MIN_TARGET_VALUE_CP is a knight, kept as it is); here the line itself is the proof."""
    if not better or not better.get("captures"):
        return None
    first = better["captures"][0]
    if first.get("i") != 0 or first.get("took") != "pawn" or first.get("by") != "mover":
        return None
    if any(c.get("i") == 1 for c in better["captures"]):
        return None                       # taken straight back: an attack or a trade, not a loose pawn
    b_end, g_end = _end(better), _end(bad)
    if (better.get("material_for_mover") or 0) < 1 or b_end is None or g_end is None:
        return None
    if b_end <= max(g_end, LEVEL):
        return None
    return {"habit": f"Before you move, check which of your pawns is loose: here {better['san']} would win "
                     f"your pawn and keep it.", "move": better["san"],
            "reason": f"{better['san']} wins a pawn that nothing protects"}


def habit_to_teach(stop: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """{"habit": text for the viewer, "move": the move that shows it, "reason": the proved why}, or None.
    Never raises: a stop whose lines it cannot read simply has no habit."""
    try:
        return _habit(stop)
    except (KeyError, TypeError, IndexError, ValueError):
        return None


def _habit(stop: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    from services.watch_session.writer import _bad_and_better

    bad, better = _bad_and_better(stop)
    if not bad:
        return None
    # Whose decision the stop is about: the side that plays the costly move's first move.
    mover_is_user = stop["is_user"]
    reasons = cost_reasons(bad, better, _who(mover_is_user), _who(not mover_is_user))
    # "it allows X" only when X comes soon: a fork ten moves later is not what the move allows.
    reasons = [x for x in reasons if not (x["why"].startswith("it lets ") and x["moves"]
                                          and _ply_of(bad, x["moves"][0]) > SOON)]   # a mate always counts
    r = _pick(reasons)
    if r is None or not r["why"].startswith(("it allows mate", "it lets ")):
        kept = _not_taken_back(stop, bad, better, mover_is_user)
        if kept:
            return kept
        if not mover_is_user:
            loose = _loose_pawn(stop, bad, better)
            if loose:
                return loose
    if r is None:
        return None
    why, moves = r["why"], r["moves"]
    if " lose more than " in why:
        # A material habit only when the line's result agrees with the count (the 18 Dec S01 m11
        # stop: a pawn up on the count, worse on the board).
        cp = bad.get("cp_at_end_for_mover")
        if not isinstance(cp, (int, float)) or cp >= -LEVEL:
            reasons = [x for x in reasons if x is not r]
            r = _pick(reasons)
            if r is None:
                return None
            why, moves = r["why"], r["moves"]
    looks_free = bad.get("label") == "looks_free"
    first = bad["san"]
    if mover_is_user:
        start = "Before you take something that looks free" if looks_free else "Before you move"
        if why.startswith("it allows mate") and _ply_of(bad, moves[0]) != 1:
            # "f6 allows Rxf8#" reads as their very next move, and the claim verifier holds it so
            # (allows_illegal). Held-out 18 Dec, h55: the mate came thirteen moves later.
            text = f"{start}: check whether it allows mate. Here after {first}, the line ends in checkmate with {moves[0]}."
        elif why.startswith("it allows mate"):
            text = f"{start}: check whether it allows mate. Here {first} allows {moves[0]}, checkmate."
        elif why.startswith("it lets ") and "make a queen" in why:
            text = f"{start}: check whether a pawn of theirs can make a queen. Here {first} allows {moves[0]}."
        elif why.startswith("it lets "):
            motif = why.rsplit(" ", 1)[-1] if why.endswith(("fork", "skewer")) else "trap"
            text = f"{start}: check whether it lets them play a {motif}. Here {first} allows {moves[0]}."
        elif " lose more than " in why:
            # The capture that takes his biggest piece, read from the line itself.
            caps = [c for c in bad.get("captures") or [] if c["by"] == "other"]
            big = max(caps, key=lambda c: (VALUE.get(c["took"], 0), -c["i"])) if caps else None
            piece = big["took"] if big else "piece"
            taker = big["san"] if big else None
            text = (f"{start}: check which of your pieces they can win. Here after {first}, {taker} wins your {piece}."
                    if taker else f"{start}: count what each side gives up. Here {first} loses more than it gets.")
        elif " instead leads to " in why or " instead is a" in why or " instead takes a free" in why:
            text = (f"Before you settle on a move, look for a stronger one that wins something: "
                    f"here {better['san']} was there. {why[0].upper() + why[1:]}.")
        else:
            kind = "a capture" if "x" in better["san"] else "a move"
            text = (f"Before you settle on a move, look for {kind} that wins more: here {better['san']} "
                    f"takes {_listed(better.get('other_lost') or [])} and loses {_listed(better.get('mover_lost') or [])}.")
    else:
        # Their move cost them: the viewer's habit is to look for what it allows.
        if why.startswith("it allows mate"):
            text = f"When they move, look for a checkmate first. Here after {first}, {moves[0]} is checkmate."
        elif why.startswith("it lets ") and "make a queen" in why:
            text = f"When they move, look for a pawn you can make a queen. Here after {first}, {moves[0]} makes a queen."
        elif why.startswith("it lets "):
            motif = why.rsplit(" ", 1)[-1] if why.endswith(("fork", "skewer")) else "trap"
            text = f"When they move, look for a {motif}. Here after {first}, {moves[0]} is a {motif}."
        elif " lose more than " in why:
            # Never pin the gain on one capture of a run of trades: say what the trades leave.
            text = (f"When they move, look for what you can win. Here after {first}, they give "
                    f"{_listed(bad['mover_lost'])} and get {_listed(bad['other_lost'])}.")
        else:
            return None                   # a reason about THEIR better move is not a habit for the viewer
    return {"habit": text, "move": (moves[0] if moves else (better or {}).get("san")), "reason": why,
            "board": bad.get("label")}
