"""Benchmark the difficulty predictor against simpler baselines.

Mohit's section 2: "Compare this approach against simpler baselines and a
directly trained human-error predictor. Adopt the method that performs best
on independent validation, rather than assuming the hybrid model must win."

So the baselines are real contenders, not strawmen. If legal-move count
alone matches the model, the model is not earning its keep and should be
said so.

SPLIT BY GAME, never by position. Positions inside one game are heavily
correlated -- same player, same opening, often the same mistake twice --
and a position-level split leaks the answer across the boundary and
inflates every metric. Section 6 says to account for that.

CONTROLS, section 5. Printed at the end, and each has a required direction:
the start position and a forced move must come out easy; a sharp
middlegame must come out harder than a quiet one. The outcome-leakage
control is structural -- the played move is not a feature, so it cannot
move the prediction -- and is asserted in the primitives test suite.
"""

import math
import sys

import numpy as np

np.random.seed(20261130)

PATH = sys.argv[1] if len(sys.argv) > 1 else "difficulty_corpus.npz"
d = np.load(PATH, allow_pickle=True)
X, y = d["X"], d["y"].astype(float)
names = [str(s) for s in d["features"]]
games, ratings, tcs = d["games"], d["ratings"], d["tcs"]
users = d["users"] if "users" in d else np.array([""] * len(y))

print("corpus: %d positions, %d games, %d players, base error rate %.4f"
      % (len(y), len(set(games.tolist())), len(set(users.tolist())), y.mean()))

# ---- split by game -------------------------------------------------------
uniq = np.array(sorted(set(games.tolist())))
np.random.shuffle(uniq)
cut = int(0.7 * len(uniq))
train_games = set(uniq[:cut].tolist())
tr = np.array([g in train_games for g in games])
te = ~tr
print("train %d positions / %d games   test %d / %d"
      % (tr.sum(), len(train_games), te.sum(), len(uniq) - cut))
print()


def brier(p, t):
    return float(np.mean((p - t) ** 2))


def logloss(p, t):
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return float(-np.mean(t * np.log(p) + (1 - t) * np.log(1 - p)))


def auc(p, t):
    order = np.argsort(p)
    ranks = np.empty(len(p), dtype=float)
    ranks[order] = np.arange(1, len(p) + 1)
    pos, neg = t.sum(), (1 - t).sum()
    if pos == 0 or neg == 0:
        return float("nan")
    return float((ranks[t == 1].sum() - pos * (pos + 1) / 2.0) / (pos * neg))


def report(label, p_tr, p_te):
    print("  %-34s AUC %.4f   Brier %.5f   logloss %.5f"
          % (label, auc(p_te, y[te]), brier(p_te, y[te]), logloss(p_te, y[te])))
    return auc(p_te, y[te])


print("BASELINES (test set, split by game)")
print("-" * 76)
base = np.full(te.sum(), y[tr].mean())
report("constant (base rate)", None, base)


def single_feature_model(idx):
    """Logistic regression on one feature, so a baseline is a fair fight."""
    from sklearn.linear_model import LogisticRegression
    m = LogisticRegression(max_iter=400)
    m.fit(X[tr][:, [idx]], y[tr])
    return m.predict_proba(X[te][:, [idx]])[:, 1]


SINGLES = ["legal_moves", "eval_before_abs", "maia_entropy", "maia_top1",
           "material_abs", "player_rating", "move_number"]
best_single = ("", 0.0)
for f in SINGLES:
    if f not in names:
        continue
    i = names.index(f)
    a = report("only %s" % f, None, single_feature_model(i))
    if a > best_single[1]:
        best_single = (f, a)

print()
print("MODELS")
print("-" * 76)
from sklearn.linear_model import LogisticRegression              # noqa: E402
from sklearn.preprocessing import StandardScaler                 # noqa: E402
from sklearn.pipeline import make_pipeline                       # noqa: E402
from sklearn.ensemble import HistGradientBoostingClassifier      # noqa: E402

lr = make_pipeline(StandardScaler(), LogisticRegression(max_iter=1500))
lr.fit(X[tr], y[tr])
a_lr = report("logistic, all features", None, lr.predict_proba(X[te])[:, 1])

# the same, with the Maia features removed -- does Maia earn its place?
maia_idx = [i for i, n in enumerate(names) if n.startswith("maia_")]
keep = [i for i in range(len(names)) if i not in maia_idx]
lr_nomaia = make_pipeline(StandardScaler(), LogisticRegression(max_iter=1500))
lr_nomaia.fit(X[tr][:, keep], y[tr])
a_nomaia = report("logistic, NO maia features", None,
                  lr_nomaia.predict_proba(X[te][:, keep])[:, 1])

gb = HistGradientBoostingClassifier(max_iter=250, learning_rate=0.07,
                                    max_depth=5, random_state=0)
gb.fit(X[tr], y[tr])
p_gb = gb.predict_proba(X[te])[:, 1]
a_gb = report("gradient boosting, all features", None, p_gb)

gb_nm = HistGradientBoostingClassifier(max_iter=250, learning_rate=0.07,
                                       max_depth=5, random_state=0)
gb_nm.fit(X[tr][:, keep], y[tr])
a_gb_nm = report("gradient boosting, NO maia", None,
                 gb_nm.predict_proba(X[te][:, keep])[:, 1])

print()
print("DOES MAIA EARN ITS PLACE?")
print("-" * 76)
print("  logistic   with %.4f  without %.4f   delta %+.4f"
      % (a_lr, a_nomaia, a_lr - a_nomaia))
print("  boosting   with %.4f  without %.4f   delta %+.4f"
      % (a_gb, a_gb_nm, a_gb - a_gb_nm))
print("  best single feature: %s at AUC %.4f" % best_single)

print()
print("THE STRICTER SPLIT: held-out PLAYERS, not just held-out games")
print("-" * 76)
print("  A game-level split still puts the same player on both sides, and")
print("  a model can learn a player rather than a position. For the")
print("  behavioural work the model must generalise to someone it has")
print("  never seen, so this is the number that matters.")
uu = np.array(sorted(set(users.tolist())))
if len(uu) >= 4:
    np.random.shuffle(uu)
    hold = set(uu[:max(1, len(uu) // 3)].tolist())
    utr = np.array([u not in hold for u in users])
    ute = ~utr
    if utr.sum() > 200 and ute.sum() > 200 and 0 < y[ute].mean() < 1:
        g2 = HistGradientBoostingClassifier(max_iter=250, learning_rate=0.07,
                                            max_depth=5, random_state=0)
        g2.fit(X[utr], y[utr])
        pu = g2.predict_proba(X[ute])[:, 1]
        print("  held-out players: %d of %d   positions %d"
              % (len(hold), len(uu), ute.sum()))
        print("  %-34s AUC %.4f   Brier %.5f   logloss %.5f"
              % ("gradient boosting, unseen players", auc(pu, y[ute]),
                 brier(pu, y[ute]), logloss(pu, y[ute])))
        print("  (compare with the by-game AUC of %.4f above; a large drop"
              % a_gb)
        print("   means the model was learning players, not positions)")
    else:
        print("  not enough held-out data to judge")
else:
    print("  only %d distinct players in this corpus -- cannot split" % len(uu))

print()
print("CALIBRATION of the best model, by decile of predicted difficulty")
print("-" * 76)
order = np.argsort(p_gb)
print("  %-12s %8s %10s %10s" % ("decile", "n", "predicted", "observed"))
for k in range(10):
    lo, hi = int(k * len(order) / 10), int((k + 1) * len(order) / 10)
    sel = order[lo:hi]
    if not len(sel):
        continue
    print("  %-12s %8d %9.3f %10.3f"
          % ("%d" % (k + 1), len(sel), p_gb[sel].mean(), y[te][sel].mean()))

print()
print("CALIBRATION by rating band (section 4)")
print("-" * 76)
rt = ratings[te]
for lo, hi in ((0, 1000), (1000, 1400), (1400, 1800), (1800, 3000)):
    sel = (rt >= lo) & (rt < hi)
    if sel.sum() < 40:
        print("  %-12s n=%-6d too few to judge" % ("%d-%d" % (lo, hi), sel.sum()))
        continue
    print("  %-12s n=%-6d predicted %.3f  observed %.3f  gap %+.3f"
          % ("%d-%d" % (lo, hi), sel.sum(), p_gb[sel].mean(),
             y[te][sel].mean(), p_gb[sel].mean() - y[te][sel].mean()))

print()
print("CALIBRATION by phase")
print("-" * 76)
mv = X[te][:, names.index("move_number")]
for lo, hi, lab in ((0, 13, "opening"), (13, 33, "middlegame"),
                    (33, 999, "endgame")):
    sel = (mv >= lo) & (mv < hi)
    if sel.sum() < 40:
        continue
    print("  %-12s n=%-6d predicted %.3f  observed %.3f  gap %+.3f"
          % (lab, sel.sum(), p_gb[sel].mean(), y[te][sel].mean(),
             p_gb[sel].mean() - y[te][sel].mean()))

print()
print("CONTROLS (section 5)")
print("-" * 76)
import chess                                                     # noqa: E402
from maia2 import model as m2model, inference as m2inf           # noqa: E402
import os                                                        # noqa: E402
sys.path.insert(0, r"C:/Users/MIISCO/smartchesscoach/backend")
# -I keeps the working directory off sys.path, so add it explicitly.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from difficulty_corpus import position_features                  # noqa: E402

mdl = m2model.from_pretrained(type="rapid", device="cpu")
prep = m2inf.prepare()
CASES = [
    ("start position", chess.STARTING_FEN, 0, "easy"),
    ("one legal move (forced)", "7k/5KQ1/8/8/8/8/8/8 b - - 0 1", 0, "easy"),
    ("quiet equal middlegame",
     "r1bq1rk1/pppp1ppp/2n2n2/2b1p3/2B1P3/2NP1N2/PPP2PPP/R1BQ1RK1 w - - 0 1",
     20, "mid"),
    ("sharp tactical middlegame",
     "r1bqk2r/pppp1ppp/2n2n2/2b1p1N1/2B1P3/8/PPPP1PPP/RNBQK2R w KQkq - 0 1",
     40, "hard"),
]
for label, fen, ev, want in CASES:
    b = chess.Board(fen)
    try:
        pr = m2inf.inference_each(mdl, prep, fen, 1500, 1500)
        pr = pr[0] if isinstance(pr, tuple) else pr
    except Exception:
        pr = {}
    f = position_features(b, 1500, ev, pr if isinstance(pr, dict) else {})
    if f is None:
        print("  %-28s no legal moves" % label)
        continue
    p = gb.predict_proba(np.asarray([f], dtype=np.float32))[0, 1]
    print("  %-28s predicted error probability %.3f   (expected %s)"
          % (label, p, want))
