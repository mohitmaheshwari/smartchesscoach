"""Engine multi-PV features for the pre-move difficulty corpus.

WHY THIS EXISTS. Section 2 of Mohit's ruling asks the measurement to
"identify all sound alternatives, not merely the single best engine move".
The first prototype did not, and the benchmark showed exactly the damage:
`eval_before_abs` came out the single most important feature (+0.0187
permutation importance), and holding one position fixed while varying only
the evaluation swung the prediction 0.034 -> 0.214. A large absolute
evaluation covers two opposite situations -- a WILD position where every
move but one throws the game, and a DEAD-WON one where almost anything
still wins -- and one number cannot tell them apart.

Multi-PV can. The clean separator is `top5_min_eval`: what the FIFTH best
move leaves you at. Dead-won, that is still a large positive. Wild, it is
already lost. Same |eval|, opposite feature.

NO OUTCOME LEAKAGE, structurally. Every function here takes a FEN and
nothing else. The move actually played, its cp_loss, the next position and
the game result are not parameters, so they cannot reach a feature. This is
the same guarantee `position_features` gives, enforced the same way.

The FENs come from the corpus .npz, which stores them for exactly this
reason, so this pass costs no Maia time and does not touch prod.

Depth 12, MultiPV 5, measured 118 ms/position on one core; the pool makes
that about 6 minutes for 17k positions on this machine.
"""

import os
import sys
import time

import numpy as np

import chess
import chess.engine

SF_DEFAULT = (r"C:/Users/MIISCO/chess-tools/engine/stockfish"
              r"/stockfish-windows-x86-64-universal.exe")

DEPTH = 12
MULTIPV = 5
SOUND_CP = 50.0        # within this of the best move, call it sound
THROW_CP = 300.0       # this far below the best move, the move throws it
MATE_NUMERIC = 3000.0  # mate rendered as centipawns, then clamped
CLAMP = 3000.0

MULTIPV_FEATURES = [
    "mpv_sound_n",            # how many of the top 5 are within 50cp of best
    "mpv_sound_frac",         # that count over the legal-move count
    "mpv_gap_12",             # best minus second best
    "mpv_gap_15",             # best minus fifth best: the spread of the top 5
    "mpv_only_move",          # 1 if the best move is 100cp clear of the rest
    "mpv_top5_min_eval",      # where the FIFTH best move leaves the mover
    "mpv_n_throw300",         # how many of the top 5 already throw 300cp
    "mpv_mate_for",           # a forced mate exists for the mover
    "mpv_mate_against",       # the mover is getting mated regardless
    "mpv_mate_dist",          # plies to that mate, 0 when there is none
    "mpv_best_capture",       # the best move is a capture
    "mpv_best_check",         # the best move gives check
    "mpv_all_top5_winning",   # every one of the top 5 is still +300 or better
    # The depth-12 best score itself. It overlaps the stored depth-18
    # eval_before, and that overlap is deliberate: with BOTH evals the
    # model reached AUC 0.7817 against 0.7782 with the deep one alone and
    # 0.7651 with this one alone. The deeper eval carries real information
    # this does not replace, so neither is dropped. A tree cannot form
    # gap_15 + top5_min_eval by itself, which is why it is stored.
    "mpv_best_eval",
    "mpv_best_eval_abs",
]

_ENGINE = None
_SF_PATH = SF_DEFAULT


def _init(sf_path):
    """One engine per worker process, reused across its whole chunk."""
    global _ENGINE, _SF_PATH
    _SF_PATH = sf_path
    _ENGINE = chess.engine.SimpleEngine.popen_uci(sf_path)
    _ENGINE.configure({"Threads": 1, "Hash": 64})


def _numeric(pov_score):
    """Mover-relative centipawns, with mate rendered large and clamped."""
    cp = pov_score.score(mate_score=int(MATE_NUMERIC))
    if cp is None:
        cp = 0
    return max(-CLAMP, min(CLAMP, float(cp)))


def multipv_features(fen, engine=None):
    """Features from the position alone. The played move is not a parameter."""
    eng = engine if engine is not None else _ENGINE
    try:
        board = chess.Board(str(fen))
    except (ValueError, TypeError):
        return None
    if not board.is_valid() or board.is_game_over():
        return None
    n_legal = board.legal_moves.count()
    if n_legal == 0:
        return None

    try:
        # A FRESH `game` object per call makes python-chess send
        # `ucinewgame`, which clears the transposition table. Without it the
        # hash carries between calls and the SAME position analysed twice
        # returns different gaps -- measured mpv_gap_12 of 8.0 then 20.0 on
        # one fixture. A feature has to be a property of the position, not
        # of whatever that worker happened to analyse before it, or the
        # corpus depends on the analysis order and nothing is reproducible.
        #
        # It must be a NEW object, not the FEN: python-chess only sends
        # `ucinewgame` when the value CHANGES, so passing the same FEN twice
        # sends nothing and the test still failed.
        infos = eng.analyse(board, chess.engine.Limit(depth=DEPTH),
                            multipv=MULTIPV, game=object())
    except Exception:                                          # noqa: BLE001
        return None
    if isinstance(infos, dict):
        infos = [infos]
    lines = []
    for info in infos:
        score = info.get("score")
        pv = info.get("pv") or []
        if score is None or not pv:
            continue
        lines.append((_numeric(score.relative), score.relative, pv[0]))
    if not lines:
        return None
    lines.sort(key=lambda t: -t[0])

    evals = [t[0] for t in lines]
    best = evals[0]
    best_rel, best_move = lines[0][1], lines[0][2]

    sound_n = sum(1 for e in evals if best - e <= SOUND_CP)
    throw_n = sum(1 for e in evals if best - e >= THROW_CP)
    second = evals[1] if len(evals) > 1 else best - CLAMP
    fifth = evals[-1]

    mate_in = best_rel.mate()
    mate_for = 1.0 if (mate_in is not None and mate_in > 0) else 0.0
    mate_against = 1.0 if (mate_in is not None and mate_in < 0) else 0.0
    mate_dist = float(abs(mate_in)) if mate_in is not None else 0.0

    return [
        float(sound_n),
        sound_n / float(n_legal),
        min(CLAMP, best - second),
        min(CLAMP, best - fifth),
        1.0 if (best - second) >= 100.0 else 0.0,
        fifth,
        float(throw_n),
        mate_for,
        mate_against,
        mate_dist,
        1.0 if board.is_capture(best_move) else 0.0,
        1.0 if board.gives_check(best_move) else 0.0,
        1.0 if (len(evals) >= 2 and fifth >= 300.0) else 0.0,
        best,
        abs(best),
    ]


def _one(args):
    idx, fen = args
    return idx, multipv_features(fen)


def main():
    corpus = sys.argv[1] if len(sys.argv) > 1 else "difficulty_corpus.npz"
    out = sys.argv[2] if len(sys.argv) > 2 else "difficulty_multipv.npz"
    workers = int(sys.argv[3]) if len(sys.argv) > 3 else 6
    sf_path = os.environ.get("CHESSGURU_STOCKFISH", SF_DEFAULT)

    d = np.load(corpus, allow_pickle=True)
    if "fens" not in d:
        print("ERROR: %s has no fens array. Rebuild it with the current "
              "difficulty_corpus.py, which stores them." % corpus)
        return 1
    fens = [str(f) for f in d["fens"]]
    print("positions: %d   depth %d   multipv %d   workers %d"
          % (len(fens), DEPTH, MULTIPV, workers), flush=True)

    import multiprocessing as mp
    rows = np.full((len(fens), len(MULTIPV_FEATURES)), np.nan,
                   dtype=np.float32)
    ok = 0
    t0 = time.perf_counter()
    with mp.Pool(workers, initializer=_init, initargs=(sf_path,)) as pool:
        for i, (idx, feats) in enumerate(
                pool.imap_unordered(_one, list(enumerate(fens)),
                                    chunksize=32)):
            if feats is not None:
                rows[idx] = feats
                ok += 1
            if (i + 1) % 2000 == 0:
                el = time.perf_counter() - t0
                print("  %d/%d  %.0fs elapsed, %.0fs left"
                      % (i + 1, len(fens), el,
                         el * (len(fens) - i - 1) / (i + 1)), flush=True)

    print("\nextracted %d of %d (%.1f%%), %.0fs"
          % (ok, len(fens), 100.0 * ok / max(1, len(fens)),
             time.perf_counter() - t0))
    np.savez_compressed(out, M=rows,
                        mpv_features=np.asarray(MULTIPV_FEATURES))
    print("wrote", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
