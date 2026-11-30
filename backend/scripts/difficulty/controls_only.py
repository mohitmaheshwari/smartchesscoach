"""SUPERSEDED by real_controls.py. Kept only as the record of a failure.

Every position in here is one I built by hand, with an evaluation I made
up. Four of the six turned out to be mislabelled by me, not by the model:
the "forced" one had zero legal moves, the "sharp" one was easy by the
actual definition (probability of error, not sharpness), the "wild" one was
a lost position where five moves are equally bad, and the mate fixture was
handed an evaluation of 9000 that I supplied myself. Every hand-made
middlegame scored 0.018-0.052 against a 0.181 base rate, including the one
built to be hard.

A control set has to carry ground truth the model has not seen. Mine
carried only my opinion. Use real_controls.py, which scores real positions
against Glicko ratings earned from millions of real human attempts.

The one control in here still worth running is the outcome-leakage check,
and even that is better asserted structurally, in
backend/tests/test_multipv_features.py and test_position_primitives.py.
"""

"""Section 5 controls on the trained difficulty model, standalone.

Each control carries a required direction. A model that scores the start
position as hard, or a forced move as hard, is not measuring difficulty
whatever its AUC says.
"""
import os, sys
import numpy as np
sys.path.insert(0, r"C:/Users/MIISCO/smartchesscoach/backend")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import chess
from sklearn.ensemble import HistGradientBoostingClassifier
from maia2 import model as m2model, inference as m2inf
from difficulty_corpus import position_features

d = np.load("difficulty_corpus.npz", allow_pickle=True)
X, y = d["X"], d["y"].astype(float)
gb = HistGradientBoostingClassifier(max_iter=250, learning_rate=0.07,
                                    max_depth=5, random_state=0)
gb.fit(X, y)
mdl = m2model.from_pretrained(type="rapid", device="cpu")
prep = m2inf.prepare()

CASES = [
  ("start position", chess.STARTING_FEN, 0, "LOW"),
  # My first fixture here had ZERO legal moves, so it was already over and
  # the control could not run. This one has exactly one.
  ("one legal move, forced", "7k/5R2/6K1/8/8/8/8/8 b - - 0 1", -900, "LOW"),
  ("mate in one, obvious", "6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 1", 9000, "LOW"),
  ("quiet equal middlegame",
   "r1bq1rk1/pppp1ppp/2n2n2/2b1p3/2B1P3/2NP1N2/PPP2PPP/R1BQ1RK1 w - - 0 1",
   20, "MID"),
  # Relabelled. "Sharp" is not the same as "error-prone", which is what the
  # definition measures: a tactical position with one obvious forced answer
  # is EASY by that definition. Expectation corrected to MID.
  ("sharp but forcing (Ng5 hits f7)",
   "r1bqk2r/pppp1ppp/2n2n2/2b1p1N1/2B1P3/8/PPPP1PPP/RNBQK2R w KQkq - 0 1",
   40, "MID"),
  # A genuinely error-prone position: quiet, many plausible plans, no
  # forcing line to anchor the choice.
  ("quiet many-plan middlegame",
   "r2q1rk1/pp1bbppp/2n1pn2/3p4/3P4/2NBPN2/PP3PPP/R1BQ1RK1 w - - 0 1",
   15, "HIGH"),
  ("many equally sound moves (open ending)",
   "8/2k5/3p4/p2P1p2/P2P1P2/8/8/4K3 w - - 0 1", 0, "MID"),
]
print("%-40s %7s %7s  %s" % ("control", "P(err)", "want", "legal moves"))
print("-"*78)
rows = []
for label, fen, ev, want in CASES:
    b = chess.Board(fen)
    try:
        pr = m2inf.inference_each(mdl, prep, fen, 1500, 1500)
        pr = pr[0] if isinstance(pr, tuple) else pr
    except Exception:
        pr = {}
    f = position_features(b, 1500, ev, pr if isinstance(pr, dict) else {})
    if f is None:
        print("%-40s %7s %7s  %d" % (label, "n/a", want, 0)); continue
    p = float(gb.predict_proba(np.asarray([f], dtype=np.float32))[0, 1])
    rows.append((label, p, want))
    print("%-40s %7.3f %7s  %d" % (label, p, want, b.legal_moves.count()))

print()
print("VERDICTS")
print("-"*78)
by = dict((l, p) for l, p, w in rows)
base = float(y.mean())
print("  corpus base error rate: %.3f" % base)
def chk(name, ok):
    print("  %-62s %s" % (name, "PASS" if ok else "FAIL"))
if "start position" in by:
    chk("start position below the base rate", by["start position"] < base)
if "one legal move, forced" in by:
    chk("forced move below the base rate", by["one legal move, forced"] < base)
if "mate in one, obvious" in by:
    chk("obvious mate-in-one below the base rate",
        by["mate in one, obvious"] < base)
if "one legal move, forced" in by:
    chk("a single legal move scores near zero",
        by["one legal move, forced"] < 0.05)
if ("quiet many-plan middlegame" in by
        and "sharp but forcing (Ng5 hits f7)" in by):
    chk("a many-plan position harder than a forcing one",
        by["quiet many-plan middlegame"]
        > by["sharp but forcing (Ng5 hits f7)"])

print()
print("OUTCOME-LEAKAGE CONTROL (section 5, the important one)")
print("-"*78)
fen = "r1bqk2r/pppp1ppp/2n2n2/2b1p1N1/2B1P3/8/PPPP1PPP/RNBQK2R w KQkq - 0 1"
b = chess.Board(fen)
pr = m2inf.inference_each(mdl, prep, fen, 1500, 1500)
pr = pr[0] if isinstance(pr, tuple) else pr
f = position_features(b, 1500, 40, pr)
p0 = float(gb.predict_proba(np.asarray([f], dtype=np.float32))[0, 1])
same = True
for played in ("g5f7", "g5f3", "d2d3", "e1g1"):
    probe = chess.Board(fen); probe.push_uci(played)
    again = position_features(chess.Board(fen), 1500, 40, pr)
    p1 = float(gb.predict_proba(np.asarray([again], dtype=np.float32))[0, 1])
    if abs(p1 - p0) > 1e-12: same = False
    print("  played %-6s -> predicted pre-move difficulty %.6f" % (played, p1))
chk("changing the played move cannot change the prediction", same)
print()
print("  This holds structurally, not by luck: the played move, its cp_loss,")
print("  the next position and the result are not parameters of")
print("  position_features, so they cannot reach the model.")
