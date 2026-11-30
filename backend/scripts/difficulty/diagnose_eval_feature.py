"""Why does an obvious mate-in-one read as HARDER than average?

Suspicion: the model is leaning on eval_before_abs, and a big absolute
evaluation means two opposite things in the corpus -- a wild position where
people blunder, and a dead-won one where they cannot. I handed the
mate-in-one fixture an eval of 9000, which clamps to 2000.

If that is the mechanism, holding the POSITION fixed and varying only the
evaluation will move the prediction a long way. That would mean the defect
is a misused feature, not only a missing one.
"""
import os, sys
import numpy as np
sys.path.insert(0, r"C:/Users/MIISCO/smartchesscoach/backend")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import chess
from sklearn.ensemble import HistGradientBoostingClassifier
from maia2 import model as m2model, inference as m2inf
from difficulty_corpus import position_features, FEATURES

d = np.load("difficulty_corpus.npz", allow_pickle=True)
X, y = d["X"], d["y"].astype(float)
gb = HistGradientBoostingClassifier(max_iter=250, learning_rate=0.07,
                                    max_depth=5, random_state=0)
gb.fit(X, y)
mdl = m2model.from_pretrained(type="rapid", device="cpu")
prep = m2inf.prepare()
base = float(y.mean())

MATE = "6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 1"
b = chess.Board(MATE)
pr = m2inf.inference_each(mdl, prep, MATE, 1500, 1500)
pr = pr[0] if isinstance(pr, tuple) else pr
print("position: mate in one by Ra8#.  corpus base error rate %.3f" % base)
print()
print("  %-14s %10s" % ("eval handed in", "P(error)"))
for ev in (0, 100, 300, 600, 1000, 2000, 9000):
    f = position_features(b, 1500, ev, pr)
    p = float(gb.predict_proba(np.asarray([f], dtype=np.float32))[0, 1])
    print("  %-14d %10.3f" % (ev, p))

print()
print("OBSERVED error rate in the corpus, by |eval_before|")
print("  If this rises with |eval|, the model is right about the corpus and")
print("  the corpus is the problem: a big evaluation covers both wild")
print("  positions and dead-won ones.")
i = list(FEATURES).index("eval_before_abs")
ev_abs = X[:, i]
print("  %-16s %8s %10s" % ("|eval| band", "n", "observed"))
for lo, hi in ((0, 50), (50, 150), (150, 400), (400, 900), (900, 2001)):
    sel = (ev_abs >= lo) & (ev_abs < hi)
    if sel.sum() < 50:
        continue
    print("  %-16s %8d %10.3f" % ("%d-%d" % (lo, hi), sel.sum(),
                                  y[sel].mean()))

print()
print("PERMUTATION IMPORTANCE on a held-out third (what is doing the work)")
from sklearn.inspection import permutation_importance
n = len(y); idx = np.arange(n); rng = np.random.default_rng(7); rng.shuffle(idx)
cut = int(0.67 * n)
tr, te = idx[:cut], idx[cut:]
g2 = HistGradientBoostingClassifier(max_iter=250, learning_rate=0.07,
                                    max_depth=5, random_state=0)
g2.fit(X[tr], y[tr])
r = permutation_importance(g2, X[te], y[te], n_repeats=4, random_state=0,
                           scoring="neg_log_loss")
order = np.argsort(-r.importances_mean)
for k in order[:9]:
    print("  %-22s %+.5f" % (FEATURES[k], r.importances_mean[k]))
