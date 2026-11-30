"""Build the pre-move difficulty prototype corpus. Features only, no outcome.

Mohit's ruling, 2026-11-30, with my recommended ordering approved: train a
human-error predictor directly, with the Maia distribution as a FEATURE
rather than as the answer, and benchmark it against simple baselines.

THE TARGET is whether a human of a known rating made a meaningful error in
this position: cp_loss >= 100 on the move they actually played. Section 3
permits exactly this -- "historical human errors may be used as training
targets and validation labels, but never as input features for the same
decision" -- so the label is read once, as y, and never enters X.

THE FEATURES are all properties of the position BEFORE the move, plus the
player's rating. Not in here, by construction: the move played, its
cp_loss, the next position, the result. The extractor is handed the FEN and
the rating and nothing else, so it cannot see them.

`eval_before` IS allowed and is not leakage: it is the engine's reading of
the position the player faced, available before they moved. What is
forbidden is the consequence of their choice.

Writes a .npz. Read-only against prod.
"""

import math
import os
import sys
import time

import numpy as np

sys.path.insert(0, r"C:/Users/MIISCO/smartchesscoach/backend")

import chess
from pymongo import MongoClient

from maia2 import model as m2model, inference as m2inf

def connect():
    """Resolved lazily, not at import. Doing it at module level meant this
    file could not be imported at all without the env var -- which broke
    `real_controls.py` and any test that wants `position_features`, since
    importing a feature extractor should never require a database."""
    uri = os.environ.get("CHESSGURU_RO_URI")
    if not uri:
        raise SystemExit(
            "set CHESSGURU_RO_URI to the read-only connection string; "
            "it is deliberately not stored in the repository")
    return MongoClient(uri, serverSelectionTimeoutMS=25000)["chess_coach"]

# Parsed inside main(): module-level argv parsing breaks every importer,
# and this module is imported by the benchmark for position_features.
ERROR_CP = 100.0        # "meaningful error", matching the catalogue's floor

FEATURES = [
    "maia_top1", "maia_entropy", "maia_top3", "maia_gini",
    "legal_moves", "capture_frac", "check_frac",
    "eval_before_abs", "eval_before_signed",
    "material_abs", "material_signed",
    "piece_count", "move_number", "in_check",
    "player_rating",
]


def position_features(board, rating, eval_before, maia_probs):
    """Everything the model may see. The played move is not a parameter."""
    legal = list(board.legal_moves)
    n = len(legal)
    if n == 0:
        return None
    caps = sum(1 for m in legal if board.is_capture(m))
    checks = sum(1 for m in legal if board.gives_check(m))

    p = sorted(maia_probs.values(), reverse=True) if maia_probs else []
    top1 = p[0] if p else 0.0
    top3 = sum(p[:3]) if p else 0.0
    ent = -sum(x * math.log(x) for x in p if x > 1e-9) if p else 0.0
    gini = 1.0 - sum(x * x for x in p) if p else 0.0

    mat = 0
    for pt, v in ((chess.PAWN, 100), (chess.KNIGHT, 300), (chess.BISHOP, 320),
                  (chess.ROOK, 500), (chess.QUEEN, 900)):
        mat += v * len(board.pieces(pt, board.turn))
        mat -= v * len(board.pieces(pt, not board.turn))

    ev = 0.0 if eval_before is None else float(eval_before)
    ev = max(-2000.0, min(2000.0, ev))          # clamp mate scores

    return [
        top1, ent, top3, gini,
        float(n), caps / float(n), checks / float(n),
        abs(ev), ev,
        float(abs(mat)), float(mat),
        float(len(board.piece_map())),
        float(board.fullmove_number), 1.0 if board.is_check() else 0.0,
        float(rating),
    ]


def main():
    db = connect()
    N_GAMES = int(sys.argv[1]) if len(sys.argv) > 1 else 400
    OUT = sys.argv[2] if len(sys.argv) > 2 else "difficulty_corpus.npz"
    print("loading maia-2 ...", flush=True)
    mdl = m2model.from_pretrained(type="rapid", device="cpu")
    prepared = m2inf.prepare()

    # PLAYER-STRATIFIED SELECTION. The first version took games in natural
    # order, which is whatever was imported first: that gave 31 players out
    # of the 59 who have analysed games, and the three largest accounts
    # (2421, 1814, 1767 games) dominated. A model can learn a player that
    # way, and the held-out-player test is the one that matters. So take up
    # to PER_PLAYER games from EVERY player, round-robin.
    #
    # 59 is a hard ceiling, not a sampling choice: that is how many players
    # have any analysed game at all.
    GAME_FIELDS = {"_id": 0, "game_id": 1, "user_color": 1, "user_rating": 1,
                   "time_control_category": 1, "user_id": 1}
    base_q = {"is_analyzed": True,
              "user_color": {"$in": ["white", "black"]},
              "user_rating": {"$gte": 600, "$lte": 2600}}
    players = [a["_id"] for a in db.games.aggregate([
        {"$match": base_q}, {"$group": {"_id": "$user_id"}}])]
    per_player = max(1, int(math.ceil(N_GAMES / float(max(1, len(players))))))
    meta = {}
    by_player = []
    for uid in players:
        q = dict(base_q)
        q["user_id"] = uid
        rows = list(db.games.find(q, GAME_FIELDS).limit(per_player))
        for g in rows:
            meta[g["game_id"]] = g
        by_player.append([g["game_id"] for g in rows])
    gids = []
    for i in range(per_player):
        for lst in by_player:
            if i < len(lst):
                gids.append(lst[i])
    print("candidate games: %d from %d players (<= %d each)"
          % (len(gids), len(players), per_player), flush=True)

    PROJ = {"_id": 0, "game_id": 1,
            "stockfish_analysis.move_evaluations.fen_before": 1,
            "stockfish_analysis.move_evaluations.cp_loss": 1,
            "stockfish_analysis.move_evaluations.eval_before": 1,
            "stockfish_analysis.move_evaluations.is_opponent_move": 1,
            "stockfish_analysis.move_evaluations.move_number": 1}

    X, y, meta_rows = [], [], []
    seen_games = 0
    t0 = time.perf_counter()
    # game_analyses docs are large (301 KB each), so fetch them in batches
    # rather than one $in over thousands of ids.
    def _analyses(ids):
        for k in range(0, len(ids), 200):
            for doc in db.game_analyses.find(
                    {"game_id": {"$in": ids[k:k + 200]}}, PROJ):
                yield doc

    for ga in _analyses(gids):
        g = meta.get(ga.get("game_id"))
        if not g:
            continue
        white = g["user_color"] == "white"
        rating = int(g["user_rating"])
        rows = [e for e in ((ga.get("stockfish_analysis") or {}).get(
            "move_evaluations") or []) if not e.get("is_opponent_move")]
        if len(rows) < 8:
            continue
        seen_games += 1
        if seen_games > N_GAMES:
            break
        for e in rows:
            fen = e.get("fen_before")
            cp = e.get("cp_loss")
            if not fen or not isinstance(cp, (int, float)):
                continue
            try:
                board = chess.Board(str(fen))
            except (ValueError, TypeError):
                continue
            if not board.is_valid() or board.is_game_over():
                continue
            ev = e.get("eval_before")
            if isinstance(ev, (int, float)) and not white:
                ev = -ev
            try:
                probs = m2inf.inference_each(mdl, prepared, str(fen),
                                             rating, rating)
                if isinstance(probs, tuple):
                    probs = probs[0]
                if not isinstance(probs, dict):
                    probs = {}
            except Exception:                                  # noqa: BLE001
                probs = {}
            feats = position_features(board, rating, ev, probs)
            if feats is None:
                continue
            X.append(feats)
            y.append(1 if float(cp) >= ERROR_CP else 0)
            meta_rows.append((g["game_id"], g.get("user_id", ""),
                              int(e.get("move_number") or 0), rating,
                              g.get("time_control_category") or "",
                              str(fen)))
        if seen_games % 50 == 0:
            print("  %d games, %d positions, %.0fs"
                  % (seen_games, len(X), time.perf_counter() - t0), flush=True)

    X = np.asarray(X, dtype=np.float32)
    y = np.asarray(y, dtype=np.int8)
    print("\ncorpus: %d positions from %d games, error rate %.3f, %.0fs"
          % (len(y), seen_games, y.mean() if len(y) else 0.0,
             time.perf_counter() - t0))
    np.savez_compressed(
        OUT, X=X, y=y,
        features=np.asarray(FEATURES),
        games=np.asarray([m[0] for m in meta_rows]),
        users=np.asarray([m[1] for m in meta_rows]),
        moves=np.asarray([m[2] for m in meta_rows], dtype=np.int32),
        ratings=np.asarray([m[3] for m in meta_rows], dtype=np.int32),
        tcs=np.asarray([m[4] for m in meta_rows]),
        # The FEN is stored so a later feature pass -- engine multi-PV, for
        # one -- can extend the corpus without re-running Maia or touching
        # prod again. Leaving it out the first time cost a full rebuild.
        fens=np.asarray([m[5] for m in meta_rows]))
    print("wrote", OUT)


if __name__ == "__main__":
    main()
