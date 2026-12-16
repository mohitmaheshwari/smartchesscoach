"""Which positions of a game become stops, and the lines each stop shows.

Ported from the Round 2 probe (screen2.py + stops2.py), with the rules Mohit
signed in docs/coach_session_engine_scope.md section 3.

  natural moves   up to three Maia-2 moves at the player's rating: the top move,
                  and the next two when Maia gives them at least NAT_P;
  stronger move   Maia-2's top move at the player's rating + STRONG;
  silence         the move played is the stronger move and costs under SILENT_LOSS;
  stop kinds      (section 9, signed 2026-12-04; 9.9, Mohit 2026-12-09) a move that cost
                  the side that played it, the viewer's or the opponent's: the move
                  played, then the stronger move; and a capture that looks free but
                  loses, which was not played: why not, from Stockfish's line read on
                  the board, where the loss is material, mate, or a piece trapped
                  within the opponent's first three moves. Nothing else: no other bad
                  moves nobody played, no "trap you could have set".
  their mistake   (Mohit, 2026-12-16, Step 7: "add stops for the chances their mistake gave
                  the student") the viewer's move right after an opponent's move that cost
                  them, when the viewer did not take the chance: asked from the viewer's
                  chair, "is there something here for you?", in place of the opponent's stop.

Numbers are the probe's. Where they came from:
  MIN_PLY 12      Maia has no move history, so its opening picks are weak (Round 1).
  60 / 150       "good" <= 60 cp lost; "fails" >= 150 lost AND the mover is no
                  longer clearly better (> 150) after it.
  looks free      any capture that does not lose material on the exchange
                  (see_gain >= CAPTURE_SEE_MIN), whether or not Maia finds it natural:
                  Stockfish decides whether its line is bad for the taker (9.10, Mohit
                  2026-12-09). Was: a capture Maia gave at least 10% that won at least a
                  pawn on the exchange. On the 9 test games: 12 capture stops, was 3.
"""
from __future__ import annotations

import io
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import chess
import chess.engine
import chess.pgn

from coach_play.coach_blunder_guard import see_gain
from services.watch_session.lines import (best, branch, clip, cost_reasons, loss_shows_early, quiet,
                                          score_move)

SCREEN_DEPTH = 14
LINE_DEPTH = 18
STRONG = 400
STRONG_CAP = 2100
MIN_PLY = 12
NAT_P = 0.10
# Any capture that does not lose material on the exchange (Mohit, 2026-12-09: "teach the
# line where there is a capture from any Stockfish point of view but the line is bad for
# who captures"). Was LOOKS_FREE_P = 0.10 (Maia must find it natural) and
# LOOKS_FREE_SEE = 100 (it must win a pawn on the exchange). A capture that loses
# material on the exchange is left out: its loss is on the board already.
CAPTURE_SEE_MIN = 0
GOOD = 60
FAIL = 150
CLEARLY_BETTER = 150
SILENT_LOSS = 100
LOST_ALREADY = -500
MIN_GAP = 4            # only between the opening-slot stop and a game stop (__init__.py)
# No cap on game stops (Mohit, 2026-12-08: "it should show up everything ... a game
# that has most teaching should have most things to teach"). Every costly move of
# the viewer whose cost survives the deeper check is a stop, and every avoided
# looks-free capture whose loss shows early. Was: three stops, four plies apart,
# one looks-free stop, and two more drops (below) that hid real mistakes.

# (fen, player_elo, opponent_elo, k) -> [(uci, probability)], best first
NaturalMoves = Callable[[str, int, int, int], List[Tuple[str, float]]]


def maia_natural_moves(provider) -> NaturalMoves:
    """Adapt services.human_behavior_engine.Maia2Provider to (fen, elo, elo, k) -> top k."""
    from services.human_behavior_engine import MoveContext

    def natural(fen: str, elo_self: int, elo_opp: int, k: int) -> List[Tuple[str, float]]:
        dist = provider.predict(MoveContext(fen=fen, player_elo=int(elo_self), opponent_elo=int(elo_opp)),
                                top_k=max(k, 5))
        if dist is None:
            raise RuntimeError("Maia-2 returned nothing (model missing or failed)")
        return [(u, float(p)) for u, p in dist.top(k)]
    return natural


def looks_free(board: chess.Board, natural_top: Sequence[Tuple[str, float]]) -> List[Tuple[str, float]]:
    """Every capture that does not lose material on the exchange, with Maia's probability
    at the player's rating (0 when Maia does not list it). Board only; Stockfish judges later."""
    p = {u: q for u, q in natural_top}
    return [(mv.uci(), p.get(mv.uci(), 0.0)) for mv in board.legal_moves
            if board.is_capture(mv) and see_gain(board, mv) >= CAPTURE_SEE_MIN]


def _screen_one(eng: chess.engine.SimpleEngine, board: chess.Board, mv: chess.Move,
                H: chess.Move, free: List[Tuple[str, float]]) -> Tuple[Optional[chess.Move], int, Dict[str, int]]:
    """The engine half of screening one position: the best move and what each candidate loses."""
    B, best_cp, _ = best(eng, board, SCREEN_DEPTH)
    cand = {H, mv} | {chess.Move.from_uci(u) for u, _ in free}
    loss = {}
    for x in cand:
        sc = best_cp if x == B else score_move(eng, board, x, SCREEN_DEPTH)[0]
        loss[x.uci()] = best_cp - sc
    return B, best_cp, loss


def screen_game(moves: Sequence[chess.Move], viewer_elo: int, user_is_white: bool,
                natural: NaturalMoves, eng: Optional[chess.engine.SimpleEngine], pool=None) -> List[Dict[str, Any]]:
    """Pass 1: every position from MIN_PLY on, both sides.

    With a pool (services.watch_session.pool.EnginePool), Maia runs here one position at a
    time and each position's engine work starts on a free engine as soon as Maia is done."""
    low, high = int(viewer_elo), min(int(viewer_elo) + STRONG, STRONG_CAP)
    board = chess.Board()
    pending = []
    for ply, mv in enumerate(moves):
        if ply < MIN_PLY or board.is_game_over():
            board.push(mv)
            continue
        fen = board.fen()
        lo = natural(fen, low, low, 5)
        hi = natural(fen, high, high, 3)
        nat = [lo[0]] + [x for x in lo[1:3] if x[1] >= NAT_P]
        H = chess.Move.from_uci(hi[0][0])
        free = looks_free(board, lo)
        here = board.copy(stack=False)
        job = pool.submit(_screen_one, here, mv, H, free) if pool else _screen_one(eng, here, mv, H, free)
        pending.append((job, {
            "ply": ply, "fen": fen, "mover": "white" if board.turn else "black",
            "is_user": board.turn == (chess.WHITE if user_is_white else chess.BLACK),
            "played": mv.uci(), "T": nat[0][0], "H": H.uci(), "nat": [[u, round(p, 3)] for u, p in nat],
            "looks_free": [[u, round(p, 3)] for u, p in free],
        }))
        board.push(mv)
    rows = []
    for job, row in pending:
        B, best_cp, loss = job.result() if pool else job
        rows.append({**row, "B": B.uci() if B else None, "best_cp": best_cp, "loss": loss,
                     "levels": [low, high]})
    return rows


def _candidates(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Positions worth trying, in priority order: looks-free captures first (most
    tempting first), then costly moves of either side (costliest first)."""
    free_rows, costly = [], []
    by_ply = {r["ply"]: r for r in rows}
    for r in rows:
        L = {k: clip(v) for k, v in r["loss"].items()}
        H, M = r["H"], r["played"]
        lh, lm = L.get(H, 0), L.get(M, 0)
        if r["best_cp"] <= LOST_ALREADY:
            continue

        def still_fine(u: str) -> bool:
            return r["best_cp"] - L.get(u, 0) > CLEARLY_BETTER

        fails = [(u, p) for u, p in r.get("looks_free") or []
                 if L.get(u, 0) >= FAIL and not still_fine(u)]
        if fails and lm <= GOOD:
            # One capture per position: the most natural, then the costliest.
            u, p = max(fails, key=lambda x: (x[1], L.get(x[0], 0)))
            free_rows.append({**r, "kinds": ["looks_free"], "free_move": u, "weight": p})
        # The good move to show: the stronger players' move when it is good, else the
        # best move. 2026-12-04, game 70d16650: Ne4 threw away +3, but stronger
        # players would have played it too, so requiring H != played hid it.
        if r["is_user"] and _handed(by_ply.get(r["ply"] - 1), r) and r["B"] and M != r["B"] and lm >= FAIL:
            # Their last move gave the viewer a chance and the viewer did not take it. Still
            # better afterwards or not, the chance is the lesson (it is not "nothing at stake").
            if not (r["best_cp"] >= 700 and r["best_cp"] - lm >= 500):
                costly.append({**r, "kinds": ["their_gift"], "good_move": r["B"], "good_label": "best",
                               "weight": lm - L.get(r["B"], 0)})
                continue
        good, label = (H, "stronger") if lh <= GOOD else (r["B"], "best")
        # Both sides (Mohit, 2026-12-09: "coach should watch all the mistakes and
        # blunders, both sides"). Was: the viewer's moves only.
        if good and M != good and lm >= FAIL and not still_fine(M):
            if r["best_cp"] >= 700 and r["best_cp"] - lm >= 500:
                continue              # nothing at stake: winning big, and the move played still wins
            costly.append({**r, "kinds": ["played_vs_stronger"], "good_move": good, "good_label": label,
                           "weight": lm - L.get(good, 0)})
    # One stop for one chance: the viewer's own chair, not also the opponent's move before it.
    gifts = {c["ply"] for c in costly if c["kinds"] == ["their_gift"]}
    costly = [c for c in costly if c["kinds"] == ["their_gift"] or c["ply"] + 1 not in gifts]
    free_rows.sort(key=lambda r: -r["weight"])
    costly.sort(key=lambda r: -r["weight"])
    return free_rows + costly


def _handed(prev: Optional[Dict[str, Any]], r: Dict[str, Any]) -> bool:
    """The opponent's move just before r cost them, and r's side to move now has a real chance."""
    if not prev or prev["is_user"] or prev["ply"] != r["ply"] - 1:
        return False
    return clip(prev["loss"].get(prev["played"], 0)) >= FAIL and r["best_cp"] >= FAIL


def their_move(game: Sequence[chess.Move], ply: int) -> Optional[Dict[str, Any]]:
    """The opponent's move that led to the stop at `ply`: its piece, square and what it took."""
    if ply < 1 or ply > len(game):
        return None
    b = chess.Board()
    for mv in game[:ply - 1]:
        b.push(mv)
    mv = game[ply - 1]
    piece = b.piece_at(mv.from_square)
    taken = b.piece_at(mv.to_square) if b.is_capture(mv) and not b.is_en_passant(mv) else (
        chess.Piece(chess.PAWN, not b.turn) if b.is_en_passant(mv) else None)
    return {"san": b.san(mv), "piece": chess.piece_name(piece.piece_type),
            "to": chess.square_name(mv.to_square),
            "took": chess.piece_name(taken.piece_type) if taken else None}


def pick_stops(rows: List[Dict[str, Any]], game: Sequence[chess.Move], eng: Optional[chess.engine.SimpleEngine],
               pool=None) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Pass 2: every candidate whose verdict survives at line depth becomes a stop.

    Candidates are judged independently, so with a pool they run on all engines at once."""
    # Where each game move captured: a stop right after a capture shows a take-back
    # as a trade, never as a piece won.
    took: Dict[int, int] = {}
    gb = chess.Board()
    for i, mv in enumerate(game):
        if mv not in gb.legal_moves:
            break
        if gb.is_capture(mv):
            took[i] = mv.to_square
        gb.push(mv)
    cands = _candidates(rows)
    judged = (pool.map(lambda e, r: _judge(e, r, game, took), cands) if pool
              else [_judge(eng, r, game, took) for r in cands])
    stops = [x for k, x in judged if k == "stop"]
    dropped = [x for k, x in judged if k == "drop"]
    return sorted(stops, key=lambda s: s["ply"]), dropped


def _beside_the_game(eng: chess.engine.SimpleEngine, board: chess.Board, line: Sequence[str],
                     game: Sequence[chess.Move]) -> Dict[str, Any]:
    """What the game really did beside a punishment line (scope section 19).

    missed             the line did not happen: the words tell it with "could" or "if";
    game_line_san      the game's moves from the stop, to the first one that leaves the line;
    game_reply_san     what the other side really played where it left the line (their first
                       reply, when it was the mover who left it);
    game_reply_missed  that move gave back at least FAIL, so it may be said to miss the punishment.
    """
    b, real = board.copy(), []
    for i, mv in enumerate(game):
        if i == len(line) or mv not in b.legal_moves:
            break
        real.append(b.san(mv))
        if real[-1] != line[i]:
            out = {"missed": True, "game_line_san": real, "game_reply_san": real[1], "game_reply_missed": False}
            if i % 2 == 1:               # the other side left the line
                top, top_cp, _ = best(eng, b, LINE_DEPTH)
                back = 0 if mv == top else clip(top_cp) - clip(score_move(eng, b, mv, LINE_DEPTH)[0])
                out.update(game_reply_san=real[-1], game_reply_missed=back >= FAIL)
            return out
        b.push(mv)
    if len(real) == len(line):
        return {"happened": True, "game_line_san": real}      # the game played the whole line
    return {"missed": True, "game_line_san": real, "game_reply_san": real[1] if len(real) > 1 else None,
            "game_reply_missed": False}                       # the game ended inside the line


def _judge(eng: chess.engine.SimpleEngine, r: Dict[str, Any], game: Sequence[chess.Move],
           took: Dict[int, int]) -> Tuple[str, Dict[str, Any]]:
    """One candidate at line depth: ("stop", stop) or ("drop", why it was dropped)."""
    kind = r["kinds"][0]
    board = chess.Board(r["fen"])
    took_on = took.get(r["ply"] - 1)
    other = (r["free_move"], "looks_free") if kind == "looks_free" else (r["good_move"], r["good_label"])
    played = branch(eng, board, chess.Move.from_uci(r["played"]), "played", LINE_DEPTH,
                    game_line=game[r["ply"]:], took_on=took_on)
    alt = branch(eng, board, chess.Move.from_uci(other[0]), other[1], LINE_DEPTH, took_on=took_on)
    # The screen judged moves at SCREEN_DEPTH; the lines are played at LINE_DEPTH.
    # Re-judge at LINE_DEPTH so a label never says the opposite of its line.
    _, deep_best, _ = best(eng, board, LINE_DEPTH)
    loss_played = clip(deep_best - played["cp_for_mover"])
    loss_alt = clip(deep_best - alt["cp_for_mover"])
    if kind == "looks_free":
        why = (None if loss_alt >= FAIL and loss_played < FAIL else "no verdict survives at line depth")
        if why is None and not loss_shows_early(alt, board.turn):
            why = "the loss does not show within the opponent's first three moves"
    else:
        why = (None if loss_played >= FAIL and loss_alt < FAIL else "no verdict survives at line depth")
    if kind == "looks_free":
        if why is None and quiet(played) and quiet(alt):
            why = "nothing the board can name"
        if why is None and alt["cp_at_end_for_mover"] > played["cp_at_end_for_mover"] - FAIL:
            why = "the capture's line does not end clearly worse than the game's"
    elif why is None and played["cp_at_end_for_mover"] > alt["cp_at_end_for_mover"] - FAIL:
        # The game's line does not show the cost: the opponent did not punish it
        # (2026-12-08, 227b774d 15...Qxe7: 16.Nxd5 wins a pawn, and exd5 loses the
        # queen to Rxe7; White played something else). Was: no stop. Now the stop
        # shows the punishment that was there, told as what could have happened.
        missed = branch(eng, board, chess.Move.from_uci(r["played"]), "played", LINE_DEPTH,
                        took_on=took_on)
        missed.update(_beside_the_game(eng, board, missed["line_san"], game[r["ply"]:]))
        # A punishment that shows nothing taken, mated or lost has nothing to teach
        # (section 19). A costly move whose own game line is shown stays, quiet or not.
        if missed.get("missed") and not cost_reasons(missed, alt):
            why = "the punishment that was missed shows no cost the board can prove"
        played = missed
    # A costly move with no capture, check or fork in either line is still a stop
    # (was dropped as "nothing the board can name"): the words then say only
    # which move was better and who stands better at the end of each line.
    if why:
        return "drop", {"ply": r["ply"], "kind": kind, "why": why, "alt": alt["san"], "alt_label": other[1],
                        "loss_played": loss_played, "loss_alt": loss_alt, "deep_best": deep_best}
    return "stop", {
        "ply": r["ply"], "move_number": r["ply"] // 2 + 1, "fen": r["fen"], "mover": r["mover"],
        "is_user": r["is_user"], "kinds": [kind], "weight": r["weight"], "levels": r["levels"],
        "best_san": board.san(chess.Move.from_uci(r["B"])) if r["B"] else None,
        "branches": [played, alt], "trap": None,
        **({"their_move": their_move(game, r["ply"])} if kind == "their_gift" else {}),
        # What the capture wins on the exchange, so the words say "wins material at
        # once" only when it does (an even trade is told as a trade).
        "capture_gain": (see_gain(board, chess.Move.from_uci(other[0])) if kind == "looks_free" else None),
    }


class UnsupportedGame(ValueError):
    """A game Watch cannot read: a variant, a set-up start, or moves that leave the rules of chess."""


def game_moves(pgn: str) -> List[chess.Move]:
    game = chess.pgn.read_game(io.StringIO(pgn or ""))
    if game is None:
        return []
    variant = (game.headers.get("Variant") or "standard").strip().lower()
    if variant not in ("standard", "chess", "from position") or game.headers.get("FEN")             or game.headers.get("SetUp") == "1":
        # 2026-12-03: a Racing Kings game, read as chess, left a position with no
        # white king and Stockfish exited on it.
        raise UnsupportedGame(f"not a standard game from the start (variant {variant!r})")
    moves = list(game.mainline_moves())
    board = chess.Board()
    for mv in moves:
        if mv not in board.legal_moves:
            raise UnsupportedGame("an illegal move in the game")
        board.push(mv)
        if not board.is_valid():
            raise UnsupportedGame("a position outside the rules of chess")
    return moves


def count_silent(rows: List[Dict[str, Any]]) -> int:
    return sum(1 for r in rows if r["played"] == r["H"] and clip(r["loss"].get(r["played"], 0)) < SILENT_LOSS)
