"""Section 5 controls, rebuilt on REAL positions with human-measured difficulty.

WHY THIS REPLACES THE OLD CONTROL SET. My first control set was six
hand-built positions with evaluations I invented. Every one of them scored
0.018-0.052 against a 0.181 base rate, including the one I had built to be
hard, and I had no way to tell whether the model was wrong or my fixture
was. It was my fixture, four times out of six. Hand-made controls cannot
validate this model, because I have no ground truth on whether my
"many-plan middlegame" is actually error-prone.

The Lichess puzzle corpus does have that ground truth. 4,423,645 rows in
prod, each carrying a Glicko `rating` earned from `nb_plays` real human
attempts, which IS an empirical measurement of how often humans fail in
that position. Nothing in it comes from ChessGuru, from my detectors, or
from my own judgement of what looks hard. Section 2 forbids counting
agreement with ChessGuru detectors as independent correctness; this is the
opposite of that.

WHAT THIS VALIDATES, AND WHAT IT CANNOT.

Validates: the ORDERING. If predicted probability of error rises across
bands of human-measured difficulty, the model has learned something real
about positions, independently of our own pipeline.

Cannot validate: the LEVEL. Every puzzle contains a decisive tactic and the
solver knows one is there, which an in-game player does not. So the
absolute numbers are not comparable with the in-game base rate, and a rank
correlation is the honest statistic rather than a calibration table.

FIELD TYPES, checked rather than assumed. `rating`, `rating_dev`,
`nb_plays` and `popularity` are ints; `moves` and `themes` are real lists.
An earlier draft of this file treated them as strings -- a reading of my
own inspection output, which had wrapped every value in str() -- and the
resulting {"rating": {"$gte": "600"}} query matched NOTHING, because BSON
does not compare a string against an int field. There is an index on
`rating`, so the numeric range query is both correct and fast.

THE REFERENCE RATING. A puzzle has no single player attached, so Maia and
the rating feature are held at a fixed reference (default 1500) for every
puzzle. That removes the player as a confound and makes the comparison a
property of the positions alone.
"""

import os
import sys
import time

import numpy as np

sys.path.insert(0, r"C:/Users/MIISCO/smartchesscoach/backend")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import chess
import chess.engine
from pymongo import MongoClient

from difficulty_corpus import position_features
from multipv_pass import multipv_features, MULTIPV_FEATURES, SF_DEFAULT

REFERENCE_RATING = 1500
# OUR COPY OF THE PUZZLE SET IS TRUNCATED. Measured 2026-11-30: the
# highest rating present is exactly 2200 and the lowest is 600, while
# Lichess's own set runs past 3000. A (2200, 2500) band therefore holds
# nothing but puzzles rated exactly 2200 -- a pile-up at the ceiling, not a
# harder band -- and it was the sole reason the monotonicity check failed
# on the first run. A (2500, 3200) band returns zero rows, and that is the
# corpus, not the reliability filters: there are 0 puzzles above 2200 even
# before rating_dev and nb_plays are applied.
#
# So the bands stop at the ceiling, and the range this control can speak
# for is 600-2200. Difficulty above 2200 is UNTESTED here.
BANDS = [(600, 1000), (1000, 1300), (1300, 1600), (1600, 1900),
         (1900, 2200)]
PER_BAND = 200
MIN_PLAYS = 200          # a Glicko rating from few attempts is noise
MAX_RATING_DEV = 80


def spearman(a, b):
    def rank(v):
        o = np.argsort(v)
        r = np.empty(len(v), dtype=float)
        r[o] = np.arange(len(v), dtype=float)
        return r
    ra, rb = rank(np.asarray(a, float)), rank(np.asarray(b, float))
    ra -= ra.mean()
    rb -= rb.mean()
    den = np.sqrt((ra ** 2).sum() * (rb ** 2).sum())
    return float((ra * rb).sum() / den) if den else float("nan")


def as_list(v):
    """`moves` and `themes` arrive as lists, but tolerate a stringified one
    rather than crashing the whole pass on a single odd row."""
    if isinstance(v, (list, tuple)):
        return list(v)
    if isinstance(v, str):
        import ast
        try:
            out = ast.literal_eval(v)
            return list(out) if isinstance(out, (list, tuple)) else []
        except (ValueError, SyntaxError):
            return []
    return []


def solver_position(doc):
    """The position the HUMAN faced: puzzle fen, then the opponent's move.

    moves[0] is the opponent's move and moves[1] is the solver's -- verified
    500/0 on mateIn1 puzzles in earlier work. Getting this backwards would
    score the wrong position entirely, and would do it silently.
    """
    mv = as_list(doc.get("moves"))
    if not mv:
        return None
    try:
        board = chess.Board(str(doc["fen"]))
        board.push(chess.Move.from_uci(str(mv[0])))
    except (ValueError, TypeError, KeyError, AssertionError):
        return None
    if board.is_game_over():
        return None
    return board


def main():
    corpus = sys.argv[1] if len(sys.argv) > 1 else "difficulty_corpus2.npz"
    mpv_in = sys.argv[2] if len(sys.argv) > 2 else "difficulty_multipv.npz"
    uri = os.environ.get("CHESSGURU_RO_URI")
    if not uri:
        print("set CHESSGURU_RO_URI to the read-only connection string")
        return 1
    sf = os.environ.get("CHESSGURU_STOCKFISH", SF_DEFAULT)

    # ---- train on the game corpus, positions + multi-PV ------------------
    d = np.load(corpus, allow_pickle=True)
    m = np.load(mpv_in, allow_pickle=True)
    M = m["M"]
    if M.shape[1] != len(MULTIPV_FEATURES):
        print("ERROR: %s has %d multi-PV columns but the current "
              "MULTIPV_FEATURES lists %d. The feature set changed since "
              "that file was built -- rerun multipv_pass.py. Mixing them "
              "would silently mislabel every feature."
              % (mpv_in, M.shape[1], len(MULTIPV_FEATURES)))
        return 1
    good = ~np.isnan(M).any(axis=1)
    X = np.hstack([d["X"], M])[good]
    y = d["y"].astype(float)[good]
    print("training on %d in-game positions (%d dropped for a missing "
          "multi-PV row), %d features, base rate %.4f"
          % (len(y), int((~good).sum()), X.shape[1], y.mean()), flush=True)

    from sklearn.ensemble import HistGradientBoostingClassifier
    gb = HistGradientBoostingClassifier(max_iter=250, learning_rate=0.07,
                                        max_depth=5, random_state=0)
    gb.fit(X, y)

    # ---- sample real puzzles, stratified by HUMAN difficulty -------------
    db = MongoClient(uri, serverSelectionTimeoutMS=25000)["chess_coach"]
    from maia2 import model as m2model, inference as m2inf
    mdl = m2model.from_pretrained(type="rapid", device="cpu")
    prepared = m2inf.prepare()
    eng = chess.engine.SimpleEngine.popen_uci(sf)
    # ONE THREAD, matching multipv_pass. Stockfish's lazy SMP is not
    # deterministic above one thread, and the corpus this model trains on
    # was built at Threads 1 -- so Threads 2 here both made the control
    # irreproducible and searched the control positions differently from
    # the training ones. Caught by a control flipping FAIL to PASS between
    # two otherwise identical runs (0.320 then 0.329 on n=54), which is
    # also a fair verdict on how decisive that control ever was.
    eng.configure({"Threads": 1, "Hash": 128})

    PROJ = {"_id": 0, "puzzle_id": 1, "fen": 1, "moves": 1, "rating": 1,
            "rating_dev": 1, "nb_plays": 1, "themes": 1}
    rows = []
    t0 = time.perf_counter()
    for lo, hi in BANDS:
        got = 0
        q = {"rating": {"$gte": lo, "$lt": hi},
             "rating_dev": {"$lte": MAX_RATING_DEV},
             "nb_plays": {"$gte": MIN_PLAYS}}
        for doc in db.lichess_puzzles.find(q, PROJ).limit(PER_BAND * 12):
            if got >= PER_BAND:
                break
            board = solver_position(doc)
            if board is None:
                continue
            fen = board.fen()
            mf = multipv_features(fen, engine=eng)
            if mf is None:
                continue
            # eval_before is already inside the multi-PV result: gap_15 is
            # best minus fifth, and top5_min_eval IS the fifth, so their sum
            # is the best score, mover-relative -- the same quantity the
            # in-game corpus reads from stored analysis. Deriving it here
            # saves a second engine call AND avoids a second search carrying
            # its own hash state, which is what made the features
            # irreproducible in the first place.
            #
            # LIMITATION, stated because it works against the model: in
            # training, eval_before comes from the analysis worker at
            # depth 18, and the depth-12 variant scored 0.7651 against
            # 0.7782. So the puzzles are scored with the WEAKER of the two
            # eval sources. A pass here is therefore meaningful; a failure
            # would be ambiguous between the model and this shift.
            ev = mf[MULTIPV_FEATURES.index("mpv_best_eval")]
            try:
                probs = m2inf.inference_each(mdl, prepared, fen,
                                             REFERENCE_RATING,
                                             REFERENCE_RATING)
                if isinstance(probs, tuple):
                    probs = probs[0]
                if not isinstance(probs, dict):
                    probs = {}
            except Exception:                                  # noqa: BLE001
                probs = {}
            pf = position_features(board, REFERENCE_RATING, ev, probs)
            if pf is None:
                continue
            rows.append((int(doc["rating"]), int(doc.get("nb_plays") or 0),
                         as_list(doc.get("themes")), pf + mf))
            got += 1
        print("  band %4d-%4d: %3d puzzles  (%.0fs)"
              % (lo, hi, got, time.perf_counter() - t0), flush=True)
    eng.quit()

    if len(rows) < 100:
        print("too few puzzles sampled to judge")
        return 1
    Xp = np.asarray([r[3] for r in rows], dtype=np.float32)
    rat = np.asarray([r[0] for r in rows], dtype=float)
    pred = gb.predict_proba(Xp)[:, 1]

    print()
    print("THE CONTROL: does predicted difficulty track HUMAN-MEASURED "
          "difficulty?")
    print("-" * 76)
    print("  %-12s %6s %14s %10s" % ("puzzle Elo", "n", "mean P(error)",
                                     "median"))
    means = []
    for lo, hi in BANDS:
        sel = (rat >= lo) & (rat < hi)
        if sel.sum() < 20:
            continue
        means.append((lo, float(pred[sel].mean())))
        print("  %-12s %6d %14.3f %10.3f"
              % ("%d-%d" % (lo, hi), int(sel.sum()), pred[sel].mean(),
                 float(np.median(pred[sel]))))
    rho = spearman(rat, pred)
    print()
    print("  Spearman rho (position level, n=%d): %+.4f" % (len(rat), rho))
    mono = all(means[i][1] <= means[i + 1][1] + 1e-9
               for i in range(len(means) - 1))
    print("  band means monotone increasing: %s" % ("YES" if mono else "NO"))
    print("  VERDICT: %s"
          % ("PASS -- the ordering is learned, against labels from outside "
             "ChessGuru" if rho > 0.15 else
             "FAIL -- predicted difficulty does not track the human "
             "measurement"))

    print()
    print("SPECIFIC CONTROLS, each on real positions with real human data")
    print("-" * 76)
    overall = float(pred.mean())
    print("  all sampled puzzles: mean P(error) %.3f" % overall)

    def theme_control(name, want, pick):
        sel = np.asarray([bool(pick(r)) for r in rows], dtype=bool)
        if sel.sum() < 15:
            print("  %-44s n=%-4d too few" % (name, int(sel.sum())))
            return
        got = float(pred[sel].mean())
        ok = got < overall if want == "LOW" else got > overall
        print("  %-44s n=%-4d %.3f  want %-4s  %s"
              % (name, int(sel.sum()), got, want, "PASS" if ok else "FAIL"))

    # mateIn1 and oneMove are NOT two controls: measured 2026-11-30, 615,442
    # of 615,442 mateIn1 puzzles also carry oneMove, a 100% overlap. Listing
    # both would report one result twice and look like corroboration.
    theme_control("mate in one (= oneMove, 100% overlap)", "LOW",
                  lambda r: "mateIn1" in r[2])
    theme_control("one move, not a mate", "LOW",
                  lambda r: "oneMove" in r[2] and "mateIn1" not in r[2])
    theme_control("hanging piece, human Elo under 1300", "LOW",
                  lambda r: "hangingPiece" in r[2] and r[0] < 1300)
    # MIS-SPECIFIED, and left here with the reason rather than deleted.
    # `veryLong` describes the whole solution LINE, while this model scores
    # the single decision it is handed -- and a long combination can open
    # with a forced or obvious move. So "longer solution therefore harder
    # first move" does not follow from the definition, which is the
    # probability of error at THIS decision. It read 0.320 against a 0.322
    # mean on n=54: no effect, exactly as the definition predicts.
    #
    # This is the same error I made with the "sharp" fixture earlier:
    # confusing a property of the position's character with the
    # probability that a human errs in it. The honest test of the same
    # intuition is rating-matched, below.
    theme_control("very long solutions (MIS-SPECIFIED, see comment)",
                  "HIGH", lambda r: "veryLong" in r[2])
    theme_control("a quiet move is required", "HIGH",
                  lambda r: "quietMove" in r[2])
    theme_control("hardest band present (1900+)", "HIGH",
                  lambda r: r[0] >= 1900)

    print()
    print("SOLUTION LENGTH AT A FIXED HUMAN DIFFICULTY")
    print("-" * 76)
    print("  Among puzzles of a SIMILAR rating, is a long solution scored")
    print("  harder than a short one? It should NOT be: the model reads one")
    print("  decision, and the puzzle rating already carries the difficulty")
    print("  of the whole line. A large gap here would mean the model is")
    print("  reading something it was not asked to read.")
    for lo, hi in ((1300, 1900), (1900, 2200)):
        band = np.asarray([lo <= r[0] < hi for r in rows], dtype=bool)
        lng = np.asarray([("veryLong" in r[2] or "long" in r[2])
                          for r in rows], dtype=bool)
        a, b = band & lng, band & (~lng)
        if a.sum() < 15 or b.sum() < 15:
            print("  %-14s too few (%d long, %d short)"
                  % ("%d-%d" % (lo, hi), int(a.sum()), int(b.sum())))
            continue
        print("  %-14s long n=%-4d %.3f   short n=%-4d %.3f   gap %+.3f"
              % ("%d-%d" % (lo, hi), int(a.sum()), a_mean := pred[a].mean(),
                 int(b.sum()), b_mean := pred[b].mean(), a_mean - b_mean))

    print()
    print("  Read these as an ORDERING check, not calibration: every puzzle")
    print("  holds a decisive tactic and the solver knows one is there, so")
    print("  the LEVEL is not comparable with the in-game base rate.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
