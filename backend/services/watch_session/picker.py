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
from services.watch_session.lines import (best, branch, clip, cost_reasons, gain_shows_at, loss_shows_early, named, quiet,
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
# A chance the opponent handed over (Mohit, 2026-12-22, his game move 20, Bxd5: "watch should
# teach this that there was a chance in the game that we didn't see"). Counted by what the
# opponent's move cost them, with the viewer at least level afterwards; was: only when the
# viewer stood HANDED_CLEAR (1.5 pawns) or more ahead.
HANDED_FLOOR = 0
HANDED_CLEAR = 150
# Below HANDED_CLEAR the chance is told as a chance only when a 600-1500 player can see it:
# one move, and the line shows the gain by FINDABLE_LAST_PLY (0 = that move, 1 = their reply,
# 2 = the viewer's next move). Otherwise the stop stays "a stronger move" as before.
FINDABLE_LAST_PLY = 2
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
                H: chess.Move, free: List[Tuple[str, float]],
                T: Optional[chess.Move] = None) -> Tuple[Optional[chess.Move], int, Dict[str, int]]:
    """The engine half of screening one position: the best move and what each candidate loses.

    T, the move Maia finds most natural at the player's rating, is scored too, so a good
    move the student found where the natural move fails can be praised (_good_finds)."""
    B, best_cp, _ = best(eng, board, SCREEN_DEPTH)
    cand = {H, mv} | {chess.Move.from_uci(u) for u, _ in free} | ({T} if T else set())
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
        T = chess.Move.from_uci(nat[0][0])
        job = (pool.submit(_screen_one, here, mv, H, free, T) if pool
               else _screen_one(eng, here, mv, H, free, T))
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
                if r["best_cp"] >= HANDED_CLEAR:
                    continue
                # Below HANDED_CLEAR the chance must still pass the findable test at line
                # depth; the usual stop for this move stays behind it as the fallback.
        good, label = (H, "stronger") if lh <= GOOD else (r["B"], "best")
        # Both sides (Mohit, 2026-12-09: "coach should watch all the mistakes and
        # blunders, both sides"). Was: the viewer's moves only.
        if good and M != good and lm >= FAIL and not still_fine(M):
            if r["best_cp"] >= 700 and r["best_cp"] - lm >= 500:
                continue              # nothing at stake: winning big, and the move played still wins
            costly.append({**r, "kinds": ["played_vs_stronger"], "good_move": good, "good_label": label,
                           "weight": lm - L.get(good, 0)})
    # One stop for one chance: the viewer's own chair, not also the opponent's move before it.
    # (A chance below HANDED_CLEAR folds the opponent's stop only once it survives: pick_stops.)
    gifts = {c["ply"] for c in costly if c["kinds"] == ["their_gift"] and c["best_cp"] >= HANDED_CLEAR}
    costly = [c for c in costly if c["kinds"] == ["their_gift"] or c["ply"] + 1 not in gifts]
    free_rows.sort(key=lambda r: -r["weight"])
    costly.sort(key=lambda r: (-r["weight"], r["kinds"] != ["their_gift"]))
    # A good move is judged too where another candidate sits on the same position: that one may
    # not survive the deeper look (G-S10-11 ply 55). pick_stops keeps one stop per position.
    return free_rows + costly + _good_finds(rows)


def _good_finds(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The viewer's good moves worth praising (Mohit, 2026-12-16, Step 8: "select meaningful
    moments, including good decisions"): the move played lost at most GOOD, and the move most
    natural at the viewer's own rating (Maia's top move, T) fails by the same test a mistake
    must pass. So the praise is proved twice over: the move was good, and the easy move was not.
    _judge re-checks both at line depth and needs a reason the board proves for T's cost.

    Rows screened before T was scored have no loss for T and give no candidate."""
    out = []
    by_ply = {r["ply"]: r for r in rows}
    for r in rows:
        T, M = r.get("T"), r["played"]
        if not r["is_user"] or not T or T == M or T not in r["loss"] or r["best_cp"] <= LOST_ALREADY:
            continue
        lt, lm = clip(r["loss"][T]), clip(r["loss"].get(M, 0))
        if lm > GOOD or lt < FAIL or r["best_cp"] - lt > CLEARLY_BETTER:
            continue
        out.append({**r, "kinds": ["good_find"], "good_move": T, "good_label": "your_level",
                    "took_chance": _handed(by_ply.get(r["ply"] - 1), r), "weight": lt - lm})
    return sorted(out, key=lambda r: -r["weight"])


# A topic is taught at most twice in one game (Mohit, 2026-12-16, Step 8: "avoid 21 repetitive
# safety lectures"). Twice, not once: the first stop shows the idea, the second lets the student
# find it again while the first is fresh; a third in the same game adds a lecture, not a lesson.
# Measured on the local copy, G-S10-11: 22 stops, 6 of them "a piece or pawn left to be taken"
# and 9 with no proved reason at all. Stops over the limit are kept on the session as
# "more_moments" (move numbers only), so nothing that happened is hidden.
MAX_PER_TOPIC = 2
TOPIC_WORDS = {
    "good_find": "a good move you found",
    "punish": "a chance their mistake gave you",
    "mate": "mate",
    "safety": "a piece or pawn left to be taken",
    "missed_win": "a chance to win material",
    "plan": "a stronger quiet move",
    "looks_free": "a capture that only looks free",
}


def stop_topic(stop: Dict[str, Any]) -> str:
    """The one idea a stop teaches, from what the board proves in its lines (lines.cost_reasons).

    mate        a line allows mate, or the better move leads to it;
    safety      the move played leaves something to be taken (it loses more than it gets, or
                lets a fork, skewer or trapped piece happen);
    missed_win  the better move wins more, and the move played gave nothing away;
    plan        nothing is taken, mated or trapped: the better move is a quieter improvement.
    Opening, known-trap, looks-free, their-mistake and good-move stops are their own topic."""
    kind = stop["kinds"][0]
    if kind == "their_gift":
        return "punish"
    if kind != "played_vs_stronger":
        return kind
    reasons = cost_reasons(stop["branches"][0], stop["branches"][1])
    if any("mate" in r["why"] for r in reasons):
        return "mate"
    if any(r["why"].startswith(("in its line", "it lets")) for r in reasons):
        return "safety"
    return "missed_win" if reasons else "plan"


# The board's pattern names (lines.PROVERS, the trapped-piece rule) as the curriculum's theme
# ideas, the keys coach memory files theme answers under ("lesson:theme:<idea>").
MOTIF_IDEA = {"mate": "mate_in_one", "fork": "fork", "skewer": "skewer", "free piece": "hanging_piece",
              "trapped piece": "trapped_piece"}
# Coach memory states (answer_memory.STATES), grouped by what Watch does with them.
NEEDS_WORK = ("open", "with_help", "struggling", "slipped")   # taught first
DOES_ALONE = ("solid_alone", "used_in_games")              # shown once a game, last


def stop_ideas(stop: Dict[str, Any]) -> List[str]:
    """The theme ideas a stop's lines prove: patterns the other side gets in the line of the
    move that costs, and patterns the better move's line gets for its own side."""
    kind = stop["kinds"][0]
    if kind not in ("played_vs_stronger", "their_gift", "good_find", "looks_free") or len(stop["branches"]) < 2:
        return []
    b0, b1 = stop["branches"][0], stop["branches"][1]
    bad, better = (b1, b0) if kind in ("good_find", "looks_free") else (b0, b1)
    names = [m for e in named(bad, by="other") for m in e["motifs"]]
    names += [m for e in named(better, by="mover") for m in e["motifs"]]
    return sorted({MOTIF_IDEA[m] for m in names if m in MOTIF_IDEA})


def _memory_rank(stop: Dict[str, Any], memory: Dict[str, str]) -> int:
    """0: an idea the student is still working on; 2: every idea is one he does alone; 1: else."""
    states = [memory.get(i) for i in stop.get("ideas") or ()]
    if any(st in NEEDS_WORK for st in states):
        return 0
    if states and all(st in DOES_ALONE for st in states):
        return 2
    return 1


def teach_once(stops: List[Dict[str, Any]], memory: Optional[Dict[str, str]] = None
               ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Keep at most MAX_PER_TOPIC stops of each topic: the viewer's own moves first, then the
    costliest. Opening and known-trap stops are not limited (one opening slot already).

    memory ({theme idea: learning state}, answer_memory.watch_memory) changes the choice (Step 8,
    point 5): a stop proving an idea the student is still working on (with help, struggling,
    slipped) is chosen first; an idea he already does alone (solid alone, used in games) is shown
    once a game and chosen last. With no memory the choice is exactly the one without it.
    Returns (kept, over the limit), each stop tagged with its topic and ideas."""
    memory = memory or {}
    for s in stops:
        s["topic"] = stop_topic(s)
        s["ideas"] = stop_ideas(s)
        s["memory_rank"] = _memory_rank(s, memory)
    order = sorted(stops, key=lambda s: (s["memory_rank"], not s["is_user"], -s.get("weight", 0)))
    used: Dict[str, int] = {}
    alone_shown: set = set()
    kept, over = [], []
    for s in order:
        t = s["topic"]
        if s["memory_rank"] == 2 and t not in ("opening", "known_trap"):
            if alone_shown & set(s["ideas"]):
                over.append({**s, "over_why": "an idea the student already finds alone, shown once already"})
                continue
        if t == "plan" and s["branches"][1]["label"] != "stronger":
            # A quiet better move with no proved reason can only be taught as "stronger players
            # play this here". When players a step above the student do not play it either,
            # it is an engine's move, not the student's next step (G-S04-14: Ne2 twice).
            over.append({**s, "over_why": "a quiet move only the engine plays: stronger players do not"})
            continue
        if t in ("opening", "known_trap") or used.get(t, 0) < MAX_PER_TOPIC:
            used[t] = used.get(t, 0) + 1
            kept.append(s)
            if s["memory_rank"] == 2:
                alone_shown.update(s["ideas"])
        else:
            over.append({**s, "over_why": f"topic {t} already taught {MAX_PER_TOPIC} times"})
    return sorted(kept, key=lambda s: s["ply"]), sorted(over, key=lambda s: s["ply"])


def _handed(prev: Optional[Dict[str, Any]], r: Dict[str, Any]) -> bool:
    """The opponent's move just before r cost them, and r's side to move now has a real chance."""
    if not prev or prev["is_user"] or prev["ply"] != r["ply"] - 1:
        return False
    return clip(prev["loss"].get(prev["played"], 0)) >= FAIL and r["best_cp"] >= HANDED_FLOOR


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


NEAR_FAIL = 20


def _deep_loss(eng: chess.engine.SimpleEngine, r: Dict[str, Any]) -> int:
    board = chess.Board(r["fen"])
    _, top, _ = best(eng, board, LINE_DEPTH)
    played, _ = score_move(eng, board, chess.Move.from_uci(r["played"]), LINE_DEPTH)
    return top - played


def _rescore_near_fail(rows: List[Dict[str, Any]], eng: Optional[chess.engine.SimpleEngine],
                       pool=None) -> List[Dict[str, Any]]:
    """An opponent's move whose screen loss sits within NEAR_FAIL of FAIL is scored again at
    LINE_DEPTH before it decides whether the student was handed a chance. Mohit's game,
    20.Bxd5: the screen read 147 to 161 across runs against a hard 150, so the same game
    had a chance in one run and none in the next. Returns new rows; the input is not changed."""
    if eng is None and pool is None:
        return rows
    by_ply = {r["ply"]: r for r in rows}
    near = [r for r in rows
            if not r["is_user"] and by_ply.get(r["ply"] + 1, {}).get("is_user")
            and abs(clip(r["loss"].get(r["played"], 0)) - FAIL) <= NEAR_FAIL]
    if not near:
        return rows
    deep = pool.map(_deep_loss, near) if pool else [_deep_loss(eng, r) for r in near]
    again = {r["ply"]: d for r, d in zip(near, deep)}
    return [{**r, "loss": {**r["loss"], r["played"]: again[r["ply"]]}, "rescored": True}
            if r["ply"] in again else r for r in rows]


_COSTLY = ("played_vs_stronger", "their_gift")


def _same_lesson(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    """b, the next move by the other side, is a costly move whose better move is the very
    punishment a's stop already shows for a's mistake: the game left a's line there."""
    if b["ply"] != a["ply"] + 1 or a["is_user"] == b["is_user"]:
        return False
    if a["kinds"][0] not in _COSTLY or b["kinds"][0] not in _COSTLY:
        return False
    line = list(a["branches"][0].get("line_san") or [])
    return len(line) > 1 and len(b["branches"]) > 1 and line[1] == b["branches"][1].get("san")


def one_lesson(stops: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """One mistake, one stop (Mohit, 2026-12-23: "you're explaining one mistake in multiple
    stops ... this is terrible"). A mistake the other side did not punish was shown twice: at
    the mistake, with the punishment that was there, and again at the other side's next move,
    with that same punishment as their better move (G-S12-18: 20.Qc2, then 20...Rxa3 with
    Bxc2 better). The pair is told once, at the student's own stop; the mistake's stop already
    says the punishment was missed. Returns (kept, folded)."""
    stops = sorted(stops, key=lambda s: s["ply"])
    folded: List[Dict[str, Any]] = []
    for a, b in zip(stops, stops[1:]):
        if a in folded or b in folded or not _same_lesson(a, b):
            continue
        folded.append(b if a["is_user"] else a)
    return [s for s in stops if s not in folded], folded


def pick_stops(rows: List[Dict[str, Any]], game: Sequence[chess.Move], eng: Optional[chess.engine.SimpleEngine],
               pool=None, memory: Optional[Dict[str, str]] = None) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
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
    rows = _rescore_near_fail(rows, eng, pool)
    cands = _candidates(rows)
    judged = (pool.map(lambda e, r: _judge(e, r, game, took), cands) if pool
              else [_judge(eng, r, game, took) for r in cands])
    stops, dropped = [], [x for k, x in judged if k == "drop"]
    for k, x in judged:                      # candidates come in priority order: first stop per ply wins
        if k == "stop" and all(s["ply"] != x["ply"] for s in stops):
            stops.append(x)
    gift_plies = {s["ply"] for s in stops if s["kinds"] == ["their_gift"]}
    folded = [s for s in stops if not s["is_user"] and s["ply"] + 1 in gift_plies]
    stops = [s for s in stops if s not in folded]
    dropped += [{"ply": s["ply"], "kind": s["kinds"][0], "why": "told at the next move, as the chance it gave"}
                for s in folded]
    stops, echoes = one_lesson(stops)
    dropped += [{"ply": s["ply"], "kind": s["kinds"][0], "is_user": s["is_user"],
                 "why": "the same lesson as the stop next to it: told once there"} for s in echoes]
    stops, over = teach_once(stops, memory)
    dropped += [{"ply": s["ply"], "move_number": s["move_number"], "kind": s["kinds"][0], "is_user": s["is_user"],
                 "topic": s["topic"], "why": s["over_why"]}
                for s in over]
    return stops, dropped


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
    elif kind == "good_find":
        # Praise only what survives the deeper look: the move played still good, the natural
        # move still failing, a reason for its cost the board proves, and no plain take-back.
        why = (None if loss_played <= GOOD and loss_alt >= FAIL else "no verdict survives at line depth")
        if why is None and played.get("takes_back_on"):
            why = "a take-back is not a find"
        if why is None and not cost_reasons(alt, played):
            why = "the natural move's cost shows nothing the board can prove"
    else:
        why = (None if loss_played >= FAIL and loss_alt < FAIL else "no verdict survives at line depth")
    if kind == "good_find":
        pass
    elif kind == "looks_free":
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
    gain_ply = None
    if kind == "their_gift" and why is None and r["best_cp"] < HANDED_CLEAR:
        gain_ply = gain_shows_at(alt, board.turn)
        if gain_ply is None or gain_ply > FINDABLE_LAST_PLY:
            why = "a chance a 600-1500 player would not see by their next move"
    if why:
        return "drop", {"ply": r["ply"], "kind": kind, "why": why, "alt": alt["san"], "alt_label": other[1],
                        "loss_played": loss_played, "loss_alt": loss_alt, "deep_best": deep_best}
    return "stop", {
        "ply": r["ply"], "move_number": r["ply"] // 2 + 1, "fen": r["fen"], "mover": r["mover"],
        "is_user": r["is_user"], "kinds": [kind], "weight": r["weight"], "levels": r["levels"],
        "best_san": board.san(chess.Move.from_uci(r["B"])) if r["B"] else None,
        **({"gain_ply": gain_ply} if gain_ply is not None else {}),
        "branches": [played, alt], "trap": None,
        **({"their_move": their_move(game, r["ply"])} if kind == "their_gift" or r.get("took_chance") else {}),
        **({"took_chance": bool(r.get("took_chance"))} if kind == "good_find" else {}),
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
