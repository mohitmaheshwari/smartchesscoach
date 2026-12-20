"""Step 2 of 2 for "What will they play?": judge every reply and say why.

Reads the engine numbers of score_probe_replies.py and writes
data/probe_judgements.json, the table services/probe_judgement.py serves.
No engine, no model, no database. Running it twice gives the same file.

JUDGING (coordinator, 20 Dec)
  1. Distance behind the best reply, in points of winning chance: 2 / 5 / 15.
  2. Searched twice (depth 24 and 28): one step apart, the kinder result;
     further apart, the deeper one. A search that finds even the best reply
     hopeless (a far-off mate) calls every move equal, so it is not used.
  3. A lost position squashes that scale, so the board is asked too, always
     against the best reply, counted equally far into both lines:
       allows a mate in MATE_MOVES or less the best avoids   -> blunder
       ends a piece (3 pawns) or more worse off              -> blunder
  4. Best move to show: the stored Lichess reply while it is judged "best",
     else the engine's.

THE WHY is written from board facts only: the watch walker's forks, skewers,
trapped pieces and mates, the material counter of line_board, and the move
purposes of watch_session.purpose. "You" is the student, "they" the side that
answers. Where nothing is proved the text is empty: the page shows the line.

    python scripts/build_probe_judgements.py raw.json
"""
from __future__ import annotations

import json
import os
import sys
from typing import Any, Dict, List, Optional, Sequence, Tuple

import chess

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from services.line_board import QUIET_PLIES, board_balance  # noqa: E402
from services.probe_judgement import TABLE_PATH, TIERS, chance, points_behind, tier  # noqa: E402
from services.watch_session.lines import NAME, VALUE, walk  # noqa: E402
from services.watch_session.purpose import in_danger, move_purpose  # noqa: E402

# Served no more, still readable: one legal move, every move equal, every move
# right (whatever he answers, it shows nothing about him), or a
# position where the best reply changes with each depth (18, 24, 28), so any
# verdict could be false.
RETIRED = {
    "p1506-08mKy": "one legal move", "p1506-077DX": "one legal move",
    "p1506-07ZAn": "every reply is equally good", "p1506-0039T": "every reply is equally good",
    "p1506-06BMo": "every reply is equally good", "p1506-02DwR": "every reply allows mate in one",
    "p1506-06lS0": "the engine cannot settle it", "p1506-03TpT": "the engine cannot settle it",
    **{f"p1506-{k}": "every reply is right" for k in ("00IF1", "06dhQ", "01ew5", "00G81", "03KJd")},
}
# Mates longer than this are a search result, not something a student could
# have seen: at depth 24 the lengths run 1-7, thin out at 8, then trail to 33
# and change with depth. A longer one counts through the points only.
MATE_MOVES = 7
MIN_PLIES, MAX_PLIES = 6, 12
PIECE = 3
HOPELESS = 1.0         # best reply under this winning chance: the scale says nothing


def moves_of(pv: Sequence[str]) -> List[chess.Move]:
    return [chess.Move.from_uci(u) for u in pv]


def settled(board: chess.Board, pv: Sequence[str], first: int = MIN_PLIES, last: int = MAX_PLIES
            ) -> Optional[Tuple[int, int]]:
    """(plies, balance for the side to move) at the first quiet point of the
    line: no check, and no capture or promotion in the next QUIET_PLIES moves.
    None when the line never settles, and then nothing is said about material."""
    b, moves = board.copy(stack=False), moves_of(pv)
    for i, mv in enumerate(moves[:last]):
        b.push(mv)
        n = i + 1
        if n < first and n < len(moves):
            continue
        if b.is_check():
            continue
        look, loud = b.copy(stack=False), False
        for nxt in moves[n:n + QUIET_PLIES]:
            loud = loud or look.is_capture(nxt) or bool(nxt.promotion)
            look.push(nxt)
        if not loud:
            return n, board_balance(b, board.turn)
    return None


def mated_in(*rows: Optional[Dict[str, Any]]) -> Optional[int]:
    """The shortest forced mate against the mover any search proved."""
    found = [-r["mate"] for r in rows if r and r["mate"] is not None and r["mate"] < 0]
    return min(found) if found else None


def judge_item(raw: Dict[str, Any]) -> Dict[str, Any]:
    board = chess.Board(raw["fen"])
    r24, r28 = {r["uci"]: r for r in raw["d24"]}, {r["uci"]: r for r in raw["d28"]}
    usable = [points_behind(raw[k]) for k in ("d28", "d24")
              if raw[k] and max(chance(r) for r in raw[k]) >= HOPELESS] or [points_behind(raw["d18"])]
    seen = {u: [p[u] for p in usable if u in p] for u in r24}
    by_points = {}
    for u, pts in seen.items():
        t = [tier(p) for p in pts]
        by_points[u] = min(t) if max(t) - min(t) <= 1 else t[0]      # t[0] is the deeper search
    points = {u: pts[0] for u, pts in seen.items()}
    best = raw["stored"] if by_points[raw["stored"]] == 0 else min(points, key=points.get)

    line = {u: (r28.get(u) or r24[u])["pv"] for u in r24}
    quiet = {u: settled(board, line[u]) for u in r24}
    mate = {u: mated_in(r24[u], r28.get(u)) for u in r24}
    best_is_mated = mate[best] is not None and mate[best] <= MATE_MOVES
    out: Dict[str, Any] = {}
    for u in r24:
        final, pulled = by_points[u], ""
        # The best line as far on as this one: a queen it loses one move later is no difference.
        ref = settled(board, line[best], quiet[u][0], len(line[best])) if quiet[u] else None
        worse = ref[1] - quiet[u][1] if ref else None
        if not best_is_mated and mate[u] is not None and mate[u] <= MATE_MOVES:
            final, pulled = 3, "mate"
        elif worse is not None and worse >= PIECE:
            final, pulled = 3, "piece"
        if raw["item_id"] in RETIRED and u == raw["stored"]:
            final, pulled = 0, ""          # an old right answer stays right
        out[u] = {"uci": u, "points": round(points[u], 1), "by_points": by_points[u],
                  "tier": final, "pulled": pulled if final != by_points[u] else "",
                  "mate": mate[u], "worse": worse, "line": line[u], "quiet": quiet[u]}
    return {"board": board, "best": best, "moves": out}


# ------------------------------------------------------------------- the why
# Every sentence is about a difference from the best reply, or about what the
# best reply does. A loss the best reply suffers too is never given as the reason.

def _taken(board: chess.Board, mv: chess.Move) -> Optional[Tuple[str, str]]:
    if not board.is_capture(mv):
        return None
    sq = mv.to_square
    if board.is_en_passant(mv):
        sq = chess.square(chess.square_file(mv.to_square), chess.square_rank(mv.from_square))
    return NAME[board.piece_type_at(sq)], chess.square_name(sq)


def _student_gains(board: chess.Board, line: Sequence[str], plies: int) -> Tuple[set, bool]:
    """(the pieces, by the square they stand on NOW, the student takes; does the student promote)."""
    b, home, got, new = board.copy(stack=False), {}, set(), False
    moves = moves_of(line)
    for i, mv in enumerate(moves[:plies]):
        if b.turn != board.turn:
            took = _taken(b, mv)
            if took:
                sq = chess.parse_square(took[1])
                got.add(home.get(sq, sq))
            # A queen that stays on the board, not a promotion taken at once.
            new = new or (mv.promotion == chess.QUEEN
                          and not (i + 1 < len(moves) and moves[i + 1].to_square == mv.to_square))
        else:
            home[mv.to_square] = home.pop(mv.from_square, mv.from_square)
        b.push(mv)
    return got, new


def _mate_threat(board: chess.Board) -> Optional[str]:
    """The move by which the student would mate at once if this side did nothing."""
    if board.is_check():
        return None
    b = board.copy(stack=False)
    b.push(chess.Move.null())
    for mv in b.legal_moves:
        san = b.san(mv)
        if san.endswith("#"):
            return san.rstrip("#")
    return None


def _stops_the_mate(board: chess.Board, mv: chess.Move) -> bool:
    """After `mv` the student has no mate at once. A check only puts a threat
    off (Qb6+ Kh1, and Qxf7 is still mate), so after a check every answer is
    tried, and the threat must be gone after all of them."""
    b = board.copy(stack=False)
    b.push(mv)
    if not b.is_check():
        return not any(b.san(x).endswith("#") for x in b.legal_moves)
    for reply in list(b.legal_moves):
        b.push(reply)
        left = not b.is_check() and _mate_threat(b)
        b.pop()
        if left:
            return False
    return True


_VERB = {"attacking": "attacks", "moving": "moves", "protecting": "protects", "blocking": "blocks",
         "putting": "puts", "bringing": "brings"}


def what_it_does(board: chess.Board, mv: chess.Move, rest: Sequence[chess.Move]) -> str:
    """What their move does, read off the board. The student is the other side."""
    san, user = board.san(mv), not board.turn
    if san.endswith("#"):
        return f"{san.rstrip('#')} is checkmate."
    mine = NAME[board.piece_type_at(mv.from_square)]
    threat = _mate_threat(board)
    stops = f" It stops {threat}, which would be checkmate." if threat and _stops_the_mate(board, mv) else ""
    took = _taken(board, mv)
    if took:
        if mv.promotion:
            return f"{san} takes your {took[0]} and makes a new {NAME[mv.promotion]}.{stops}"
        if took[0] == mine and mine != "pawn" and rest and rest[0].to_square == mv.to_square:
            return f"{san} trades {mine}s.{stops}"
        return f"{san} takes your {took[0]} on {took[1]}.{stops}"
    if mv.promotion:
        return f"{san} makes a new {NAME[mv.promotion]}.{stops}"
    if board.is_castling(mv):
        return f"{san} gets their king out of the middle.{stops}"
    after = board.copy(stack=False)
    after.push(mv)
    if mine != "king" and in_danger(board, mv.from_square) and not in_danger(after, mv.to_square):
        return f"{san} moves their {mine} out of attack.{stops}"
    p = move_purpose(board, mv, user, rest)
    does = ""
    if p and p["kind"] in ("attacks", "protects", "develops", "open_file"):
        first, others = p["text"].split(" ", 1)
        does = f"{_VERB[first]} {others}"
    if after.is_check():
        return f"{san} gives check and {does}.{stops}" if does else \
            f"{san} gives check, so you have to answer it first.{stops}"
    if does:
        return f"{san} {does}.{stops}"
    return f"{san} stops {threat}, which would be checkmate." if stops else ""


def won_piece(board: chess.Board, line: Sequence[chess.Move]) -> Optional[Tuple[int, str, str]]:
    """(ply, move, piece): the piece their winning line really comes out ahead by, within two more
    moves. Captures on one square are counted together, so Rxe8 Rxe8 Qxe8 Qxe8 Rxe8 wins a rook and
    not the queen taken last, and Qh8+ Bxh8 Rxh8 has won nothing yet. None when there is none."""
    b, steps = board.copy(stack=False), []
    for mv in line[:9]:
        took = _taken(b, mv)
        steps.append((b.san(mv), mv.to_square, took[0] if took else "", VALUE[took[0]] if took else 0))
        b.push(mv)
    ahead = 0
    i = 0
    while i < len(steps):
        j, net = i, 0
        while j < len(steps) and steps[j][2] and steps[j][1] == steps[i][1]:
            net += steps[j][3] if j % 2 == 0 else -steps[j][3]
            j += 1
        ahead += net
        if i > 4:
            return None
        if net >= 2 and ahead >= 2:
            mine = [k for k in range(i, j) if k % 2 == 0 and VALUE[steps[k][2]] >= PIECE]
            even = len(mine) > 1 and steps[i][3] == steps[i + 1][3]       # the first two captures were a trade
            for k in mine[1:] if even else mine:
                if steps[k][3] == net or k == mine[-1] or not even:
                    return k, steps[k][0], steps[k][2]
        i = max(j, i + 1)
    return None


def what_it_wins(board: chess.Board, line: Sequence[chess.Move]) -> Tuple[str, int]:
    """(what their winning reply takes one or two moves later, plies to show).
    "Nf6+ gives check" and "Rxd8 trades rooks" are true and miss the point: the
    queen or the bishop falls on the next move. Empty when the first move
    already takes it for good, or the line wins no piece."""
    won = won_piece(board, line)
    if not won or won[0] == 0:
        return "", 0
    if won[0] == 2:
        after = board.copy(stack=False)
        after.push(line[0])
        return f"After {after.san(line[1])}, {won[1]} takes your {won[2]}.", 3
    return f"Later {won[1]} takes your {won[2]}.", won[0] + 1


def lets_it_go(board: chess.Board, line: Sequence[chess.Move], best_line: Sequence[chess.Move]) -> str:
    """The best reply wins a piece soon; this line never takes one like it."""
    won = won_piece(board, best_line)
    if not won:
        return ""
    b = board.copy(stack=False)
    for i, mv in enumerate(line):
        took = _taken(b, mv)
        if i % 2 == 0 and took and VALUE[took[0]] >= VALUE[won[2]]:
            return ""
        b.push(mv)
    return f"{board.san(line[0])} lets your {won[2]} get away. {board.san(best_line[0])} would win it."


def pawn_runs(board: chess.Board, line: Sequence[chess.Move]) -> str:
    """Their pawn move whose own pawn makes a queen in the line and keeps it."""
    if board.piece_type_at(line[0].from_square) != chess.PAWN:
        return ""
    at = line[0].to_square
    for i, mv in enumerate(line[2:], 2):
        if i % 2 == 0 and mv.from_square == at:
            at = mv.to_square
            if mv.promotion == chess.QUEEN:
                kept = i + 1 >= len(line) or line[i + 1].to_square != at
                return f"{board.san(line[0])} pushes their pawn closer to making a new queen." if kept else ""
        elif i % 2 and mv.to_square == at:
            return ""
    return ""


def what_it_allows(board: chess.Board, m: Dict[str, Any], best: Dict[str, Any], best_san: str) -> Tuple[str, int]:
    """(why their move is worse than the best one, plies of the line to show)."""
    mv = moves_of(m["line"])
    san = board.san(mv[0])
    after = board.copy(stack=False)
    after.push(mv[0])
    if best_san.endswith("#"):
        return f"{san} misses {best_san.rstrip('#')}, which is checkmate.", min(len(mv), 4)
    if len(mv) < 2:
        return "", 1
    reply = after.san(mv[1])
    if m["mate"] is not None and m["mate"] <= MATE_MOVES and not (best["mate"] and best["mate"] <= MATE_MOVES):
        if m["mate"] == 1:
            mates = [after.san(x) for x in after.legal_moves if after.san(x).endswith("#")]
            return f"{san} lets you play {reply if reply in mates else mates[0]}, checkmate.", 2
        return (f"{san} lets you force checkmate, starting with {reply}.",
                min(len(mv), 2 * m["mate"]) if m["mate"] <= 3 else 2)
    worse = m["worse"] or 0
    if worse < 1:
        return "", min(len(mv), 4)
    end = m["quiet"][0]
    tail = f" They end up {_size(worse)} worse off than after {best_san}."
    lost, new_queen = _student_gains(board, m["line"], end)
    also_lost, also_new = _student_gains(board, best["line"], max(end, MIN_PLIES))
    took = _taken(after, mv[1])
    traded = False
    if took:
        sq = chess.parse_square(took[1])
        stood = mv[0].from_square if sq == mv[0].to_square else sq
        back = len(mv) > 2 and mv[2].to_square == mv[1].to_square
        won = VALUE[took[0]] - (VALUE[NAME[after.piece_type_at(mv[1].from_square)]] if back else 0)
        traded = won < 1
        # The piece named must be about what they really end up short of: a queen
        # they mostly win back is not the point ("take their queen ... a pawn worse off").
        fits = worse >= VALUE[took[0]] if took[0] != "pawn" else worse == 1
        if not traded and fits and (stood not in also_lost or won >= PIECE):
            return f"{san} lets you take their {took[0]} on {took[1]}.{tail}", end
    big = bool(took) and not traded and VALUE[took[0]] >= PIECE     # then no later fork is the point
    if new_queen and not also_new:
        return f"{san} lets your pawn through to make a new queen.", end
    for e in walk(board, mv[:8], board.turn)["events"]:
        if e["by"] != "other" or e["i"] > 3 or big or (traded and e["i"] == 1):
            continue
        for t in e.get("trapped") or []:
            if worse < VALUE[t["piece"]]:
                continue
            return f"{san} lets you play {e['san']}, which traps their {t['piece']}.{tail}", end
        for motif in ("fork", "skewer"):
            if motif in e["motifs"]:
                return f"{san} lets you play {e['san']}, a {motif}.{tail}", max(end, e["i"] + 1)
    gain = _taken(board, moves_of(best["line"])[0])
    # A pawn left alone is not why they end up a piece short.
    if gain and not board.is_capture(mv[0]) and worse >= VALUE[gain[0]] and not (gain[0] == "pawn" and worse >= PIECE):
        return f"{san} leaves your {gain[0]} on {gain[1]} alone.{tail}", end
    return f"After {san} they end up {_size(worse)} worse off than after {best_san}.", end


def _size(points: int) -> str:
    """How much worse off, in words and never a number (the page shows none)."""
    return ("a queen" if points >= 9 else "a rook" if points >= 5 else "a piece" if points >= 3
            else "some pawns" if points == 2 else "a pawn")


# The wrong reply most players would really choose is what the best one is
# explained against. Maia picks WHICH move to mention, never how good it is.
NATURAL = 0.15


def contrast(moves: Dict[str, Any], maia: Dict[str, Dict[str, float]]) -> Optional[Dict[str, str]]:
    odds = {u: max(level[u] for level in maia.values()) for u in moves}
    wrong = [u for u, m in moves.items() if m["judgement"] in TIERS[2:] and m["why"] and odds[u] >= NATURAL]
    if not wrong:
        return None
    u = max(wrong, key=odds.get)
    first = moves[u]["why"].split(". ")[0].rstrip(".")
    return {"uci": u, "text": first.replace(" ", " instead ", 1) + "."} if first.startswith(moves[u]["san"]) else None


def findable(moves: Dict[str, Any], maia: Dict[str, Dict[str, float]]) -> Dict[str, float]:
    """Maia level -> the share of those players who play a reply we count right."""
    right = [u for u, m in moves.items() if m["judgement"] in TIERS[:2]]
    return {level: round(sum(odds[u] for u in right), 3) for level, odds in maia.items()}


def build(raws: List[Dict[str, Any]]) -> Dict[str, Any]:
    items: Dict[str, Any] = {}
    for raw in raws:
        iid = raw["item_id"]
        j = judge_item(raw)
        board, best = j["board"], j["moves"][j["best"]]
        best_mv = moves_of(best["line"])
        best_san = board.san(best_mv[0])
        why_best = what_it_does(board, best_mv[0], best_mv[1:])
        # In the first 40 they are losing whatever they play. In the later ones
        # his move was the mistake and this reply wins, so say what it wins.
        winning, shown = chance(next(r for r in raw["d24"] if r["uci"] == best["uci"])) > 50, 4
        if winning:
            wins, upto = what_it_wins(board, best_mv)
            why_best = " ".join(x for x in (why_best or pawn_runs(board, best_mv), wins) if x)
            shown = max(shown, upto)
        others = [m for m in j["moves"].values() if m["uci"] != best["uci"]]
        if others and all(m["tier"] == 3 for m in others):
            why_best = (f"{why_best} Every other move is much worse for them." if winning
                        else f"{why_best} Every other move costs them much more.").strip()
        moves = {}
        for u, m in sorted(j["moves"].items(), key=lambda kv: (kv[1]["tier"], kv[1]["points"], kv[0])):
            mv = moves_of(m["line"])
            if u == best["uci"]:
                why, plies = why_best, min(len(mv), shown)
            elif m["tier"] <= 1:
                why, plies = what_it_does(board, mv[0], mv[1:]), min(len(mv), 4)
            else:
                why, plies = what_it_allows(board, m, best, best_san)
                if winning and not why:
                    why = lets_it_go(board, mv, best_mv)
            moves[u] = {"san": board.san(mv[0]), "judgement": TIERS[m["tier"]], "why": why,
                        "pv": " ".join(m["line"]), "show": plies, "points": m["points"],
                        **({"pulled_down_by": m["pulled"]} if m["pulled"] else {})}
        against = contrast(moves, raw["maia"])
        if not why_best and not against and sum(m["tier"] <= 1 for m in j["moves"].values()) > 1:
            moves[best["uci"]]["why"] = "Several moves are good for them here."
        items[iid] = {"fen": raw["fen"], "best": best["uci"], "stored": raw["stored"],
                      "findable": findable(moves, raw["maia"]),
                      **({"against": against} if against else {}),
                      **({"retired": RETIRED[iid]} if iid in RETIRED else {}), "moves": moves}
    return {"generated_by": "backend/scripts/build_probe_judgements.py",
            "engine": raws[0]["engine"] + ", depth 24, near a cut-off again at depth 28",
            "items": items}


def main() -> int:
    with open(sys.argv[1], encoding="utf-8") as fh:
        raws = json.load(fh)
    with open(TABLE_PATH, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(build(raws), fh, indent=1, ensure_ascii=False)
        fh.write("\n")
    print("wrote", TABLE_PATH)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
