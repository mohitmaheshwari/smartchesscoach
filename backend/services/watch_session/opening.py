"""The opening and known traps in a Watch session (docs/coach_session_engine_scope.md section 8).

Sources, and why only these:
  opening names   data/lichess/lichess_openings.json via services.lichess_openings_local:
                  every named position, looked up by position, so a transposed move
                  order still finds its name. Named all 50 Round 2 games.
  named lines     a move is "a named move" when the position after it is in that list.
                  A side LEAVES the named lines when it plays a move that is not a named
                  move while one existed. The stored game_analyses.opening_deviation is
                  NOT used: it matches only the player's own moves (2026-12-04: two
                  Sicilians called "Scotch Game", "book moves" that lose).
  known traps     data/trap_school.json only: Stockfish decided each winner and players
                  rated 1000-1800 really played each line. The curriculum's own traps
                  are unverified and trigger on generic positions; they are not used.

Rules (section 8.3, numbers measured on the 50 Round 2 games):
  opening stop    the move left the named lines; it cost >= OPENING_LOSS at LINE_DEPTH;
                  a named move is within NAMED_CLOSE of the engine's best. 9 of 50 games.
  known trap      the game reached a trap's set-up position (the victim fell in or
                  avoided it), or the setter was one move from setting it and the set-up
                  move costs no more than GOOD. 1 + 2 of 50 games.
  trap to know    a verified trap from the game's own opening: the game and the trap's
                  set-up share a position at least SHARED_PLY plies in.
One opening-slot stop per game at most, on top of the three game stops; a known trap
wins the slot over an opening departure (traps are what catch players at this level).

Opening stop or opening note (2026-12-04, after reading the 11 written opening stops):
most departures cost half a pawn but leave both lines "about level", and a stop that
ends "both moves are fine" teaches a 1000-1500 player nothing. So a departure is a full
STOP only when its consequence shows on the board (the played line ends in a worse
verdict band than the main move's, or the other side names a pattern in it). Otherwise
it is a NOTE: the board pauses on it while the game plays and shows, from the facts
alone, the opening's name, a main move and the move played. No model words, no verdict.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import chess
import chess.engine

from services.lichess_openings_local import name_for_fen
from services.watch_session.lines import best, branch, clip, end_cp, san_line, score_move, walk

BAND = 150                  # "clearly better", the same bar the writer's verdicts use
OPENING_PLIES = 40          # the opening part of a game, for names, departures and traps
OPENING_LOSS = 50
NAMED_CLOSE = 30
GOOD = 60
SHARED_PLY = 4
DEPTH = 18                  # the same depth the stop lines are played and re-judged at

TRAP_SCHOOL = Path(__file__).resolve().parents[2] / "data" / "trap_school.json"


def _epd(board: chess.Board) -> str:
    return " ".join(board.fen().split(" ")[:4])


def _named(board: chess.Board) -> Optional[str]:
    hit = name_for_fen(board.fen())
    return hit[0] if hit else None


def family(name: Optional[str]) -> Optional[str]:
    return name.split(":")[0].strip() if name else None


def opening_name(moves: Sequence[chess.Move]) -> Optional[Dict[str, Any]]:
    """The most specific named position the game reached in its opening part."""
    b = chess.Board()
    out = None
    for i, mv in enumerate(moves[:OPENING_PLIES]):
        b.push(mv)
        hit = name_for_fen(b.fen())
        if hit:
            out = {"name": hit[0], "eco": hit[1], "ply": i}
    if out:
        out["family"] = family(out["name"])
    return out


def _named_moves(board: chess.Board) -> List[chess.Move]:
    out = []
    for mv in board.legal_moves:
        board.push(mv)
        if name_for_fen(board.fen()):
            out.append(mv)
        board.pop()
    return out


def departures(moves: Sequence[chess.Move]) -> List[Dict[str, Any]]:
    """The first move by each side that left the named lines while a named move existed. No engine."""
    b = chess.Board()
    out: Dict[bool, Dict[str, Any]] = {}
    last_name = None
    for ply, mv in enumerate(moves[:OPENING_PLIES]):
        here = _named(b)
        if here:
            last_name = here
        if b.turn not in out:
            kids = _named_moves(b) if here or ply == 0 else []
            if kids and mv not in kids:
                out[b.turn] = {"ply": ply, "fen": b.fen(), "played": mv, "named": kids, "opening": last_name}
        if len(out) == 2:
            break
        b.push(mv)
    return sorted(out.values(), key=lambda d: d["ply"])


@lru_cache(maxsize=1)
def trap_school() -> List[Dict[str, Any]]:
    traps = json.loads(TRAP_SCHOOL.read_text(encoding="utf-8"))["traps"]
    out = []
    for t in traps:
        b = chess.Board()
        path = [_epd(b)]
        setup = []
        for s in t["setup_san"]:
            mv = b.parse_san(s)
            setup.append(mv)
            b.push(mv)
            path.append(_epd(b))
        steps = []
        for s in t["steps"]:
            mv = b.parse_san(s["san"])
            steps.append(mv)
            b.push(mv)
        fam, fb = None, chess.Board()
        for mv in setup:
            fb.push(mv)
            fam = family(_named(fb)) or fam
        out.append({"key": t["key"], "name": t["name"], "setter": t["setter"], "victim": t["victim"],
                    "tempting_san": t["tempting_move"], "setup": setup, "steps": steps, "path": path,
                    "family": fam})
    return out


def trap_encounters(moves: Sequence[chess.Move]) -> List[Dict[str, Any]]:
    """Trap-school positions the game reached, or was one move from. No engine.

    kind  fell      the game reached the set-up and the victim played the tempting move;
          avoided   the game reached the set-up and the victim played something else;
          not_set   the setter was one move from the set-up and played something else.
    """
    b = chess.Board()
    seen = [_epd(b)]
    for mv in moves[:OPENING_PLIES]:
        b.push(mv)
        seen.append(_epd(b))
    out = []
    for t in trap_school():
        setup_epd, before_epd = t["path"][-1], t["path"][-2]
        for ply, e in enumerate(seen[:-1]):
            if e == setup_epd:
                board = _board_at(moves, ply)
                played_san = board.san(moves[ply])
                out.append({"trap": t, "ply": ply, "fen": board.fen(),
                            "kind": "fell" if played_san.rstrip("+#") == t["tempting_san"].rstrip("+#") else "avoided"})
                break
            if e == before_epd and seen[ply + 1] != setup_epd and t["setup"]:
                board = _board_at(moves, ply)
                if board.is_legal(t["setup"][-1]):
                    out.append({"trap": t, "ply": ply, "fen": board.fen(), "kind": "not_set"})
                break
    return sorted(out, key=lambda x: x["ply"])


def _board_at(moves: Sequence[chess.Move], ply: int) -> chess.Board:
    b = chess.Board()
    for mv in moves[:ply]:
        b.push(mv)
    return b


def trap_to_know(moves: Sequence[chess.Move], user_color: str, skip_keys: Sequence[str] = ()
                 ) -> Optional[Dict[str, Any]]:
    """A verified trap from this game's own opening, for the closing card. No engine, no words.

    The game and the trap's set-up must share a position SHARED_PLY plies in or deeper,
    AND the trap's opening family must be the game's (2026-12-04 smoke run: sharing
    1.e4 e5 2.Nf3 Nc6 alone offered an Italian trap to a Ponziani and a Scotch).
    A trap where the viewer's side is the victim comes first: it is the one they must know.
    """
    game_family = (opening_name(moves) or {}).get("family")
    b = chess.Board()
    seen = {}
    for i, mv in enumerate(moves[:OPENING_PLIES]):
        b.push(mv)
        seen.setdefault(_epd(b), i + 1)
    picks = []
    for t in trap_school():
        if t["key"] in skip_keys:
            continue
        shared = max((p for p, e in enumerate(t["path"]) if p >= SHARED_PLY and seen.get(e) == p), default=0)
        if shared and t["family"] and t["family"] == game_family:
            picks.append((t["victim"] != user_color, -shared, t))
    if not picks:
        return None
    t = sorted(picks, key=lambda x: x[:2])[0][2]
    line = t["setup"] + t["steps"]
    return {"key": t["key"], "name": t["name"], "setter": t["setter"], "victim": t["victim"],
            "moves": san_line(chess.Board(), line), "setup_plies": len(t["setup"]), "family": t["family"]}


def _line(eng: chess.engine.SimpleEngine, board: chess.Board, line: List[chess.Move], label: str,
          happened: bool, shown: Optional[int] = None) -> Dict[str, Any]:
    """A verified line (a trap's), shown in full; scored like every other line.

    A line is never cut in the middle of a trade: when it ends on a capture and the
    engine's reply takes back on that square, the reply is shown too (2026-12-04: the
    Petroff Marshall line ended on Nxd8 and the words said only "they lost the queen").
    """
    line = list(line)
    shown = shown or len(line)
    end = board.copy()
    for mv in line:
        end.push(mv)
    for _ in range(0 if happened else 2):   # the game's own line is never extended by the engine
        last = end.peek()
        before = end.copy()
        before.pop()
        if not before.is_capture(last) or end.is_game_over():
            break
        reply, _, _ = best(eng, end, DEPTH)
        if reply is None or reply.to_square != last.to_square or not end.is_capture(reply):
            break
        line.append(reply)
        end.push(reply)
    cp, _ = score_move(eng, board, line[0], DEPTH)
    w = walk(board, line, board.turn, max_plain=shown if happened else len(line))
    w["cp_at_end_for_mover"] = end_cp(eng, w, board.turn)
    return {"label": label, "uci": line[0].uci(), "san": board.san(line[0]), "cp_for_mover": clip(cp),
            "happened": happened, "line_san": san_line(board, line)[:w["shown_plies"]], **w}


def _stop_base(board: chess.Board, ply: int, user_color: str, kinds: List[str], weight: int) -> Dict[str, Any]:
    mover = "white" if board.turn == chess.WHITE else "black"
    return {"ply": ply, "move_number": ply // 2 + 1, "fen": board.fen(), "mover": mover,
            "is_user": mover == user_color, "kinds": kinds, "weight": weight, "levels": None,
            "best_san": None, "trap": None}


def known_trap_stop(enc: Dict[str, Any], moves: Sequence[chess.Move], user_color: str,
                    eng: chess.engine.SimpleEngine) -> Optional[Dict[str, Any]]:
    t, ply = enc["trap"], enc["ply"]
    board = chess.Board(enc["fen"])
    trap_line: Optional[List[chess.Move]] = None
    if enc["kind"] == "not_set":
        trap_line = [t["setup"][-1]] + t["steps"]
        _, best_cp, _ = best(eng, board, DEPTH)
        if clip(best_cp) - clip(score_move(eng, board, trap_line[0], DEPTH)[0]) > GOOD:
            return None              # setting it would cost too much if the victim answers well
    elif enc["kind"] == "avoided":
        trap_line = t["steps"]
    if enc["kind"] == "fell":
        # The game IS the trap: show the game as far as the trap line goes.
        # Two more game moves are passed so the walker can show a recapture (never cut mid-trade).
        played = _line(eng, board, list(moves[ply:ply + len(t["steps"]) + 2]), "played", happened=True,
                       shown=len(t["steps"]))
    else:
        played = branch(eng, board, moves[ply], "played", DEPTH, game_line=moves[ply:])
    stop = _stop_base(board, ply, user_color, ["known_trap"], 0)
    stop["branches"] = [played]
    if trap_line:
        stop["branches"].append(_line(eng, board, trap_line, "known_trap", happened=False))
    stop["known_trap"] = {"key": t["key"], "name": t["name"], "kind": enc["kind"], "setter": t["setter"],
                          "victim": t["victim"], "tempting_san": t["tempting_san"]}
    stop["opening"] = {"name": _named(board)}
    return stop


def opening_stop(dep: Dict[str, Any], moves: Sequence[chess.Move], user_color: str,
                 eng: chess.engine.SimpleEngine) -> Optional[Dict[str, Any]]:
    board = chess.Board(dep["fen"])
    _, best_cp, _ = best(eng, board, DEPTH)
    played_loss = clip(best_cp) - clip(score_move(eng, board, dep["played"], DEPTH)[0])
    if played_loss < OPENING_LOSS:
        return None
    named = sorted(((clip(best_cp) - clip(score_move(eng, board, m, DEPTH)[0]), m) for m in dep["named"]),
                   key=lambda x: x[0])
    if named[0][0] > NAMED_CLOSE:
        return None
    usual = named[0][1]
    ply = dep["ply"]
    stop = _stop_base(board, ply, user_color, ["opening"], played_loss)
    stop["best_san"] = board.san(usual)
    stop["branches"] = [branch(eng, board, moves[ply], "played", DEPTH, game_line=moves[ply:]),
                        branch(eng, board, usual, "book", DEPTH)]
    stop["opening"] = {"name": dep["opening"]}
    played, book = stop["branches"]
    band = lambda cp: (cp > BAND) - (cp < -BAND)  # noqa: E731
    shows = band(played["cp_at_end_for_mover"]) < band(book["cp_at_end_for_mover"]) or any(
        e["by"] == "other" for e in played["events"])
    stop["mild"] = not shows
    return stop


def note_of(stop: Dict[str, Any]) -> Dict[str, Any]:
    """The opening note for a mild departure: facts only, the page builds the sentence."""
    return {"ply": stop["ply"], "move_number": stop["move_number"], "name": stop["opening"]["name"],
            "main_san": stop["best_san"], "played_san": stop["branches"][0]["san"], "is_user": stop["is_user"]}


def opening_slot(moves: Sequence[chess.Move], user_color: str, eng: chess.engine.SimpleEngine
                 ) -> Dict[str, Optional[Dict[str, Any]]]:
    """{"stop": the one opening-slot stop or None, "note": an opening note or None}.

    A known trap wins the slot. Then a departure whose consequence shows. A mild
    departure becomes the note. The player's own departure comes before the opponent's.
    """
    for enc in trap_encounters(moves):
        s = known_trap_stop(enc, moves, user_color, eng)
        if s:
            return {"stop": s, "note": None}
    cands = [s for s in (opening_stop(d, moves, user_color, eng) for d in departures(moves)) if s]
    real = [s for s in cands if not s["mild"]]
    if real:
        return {"stop": max(real, key=lambda s: (s["is_user"], s["weight"])), "note": None}
    if cands:
        return {"stop": None, "note": note_of(max(cands, key=lambda s: (s["is_user"], s["weight"])))}
    return {"stop": None, "note": None}
