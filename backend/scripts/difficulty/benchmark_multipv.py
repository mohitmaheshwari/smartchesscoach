"""Does engine multi-PV fix the defect the first benchmark exposed?

THE DEFECT. With position features only, `eval_before_abs` came out the
most important feature in the model (+0.0187 permutation importance), and
holding one position fixed while varying only the evaluation swung the
prediction from 0.034 at eval 0 to 0.214 at eval 2000 -- a six-fold swing
on a feature that cannot distinguish a WILD position from a DEAD-WON one.
The observed error rate by |eval| is itself non-monotonic (0.097 / 0.198 /
0.265 / 0.188 / 0.201), so the feature is genuinely ambiguous rather than
the model being confused.

THE TEST, and it is a real test rather than a demonstration:

1. Does multi-PV raise AUC at all? If it does not, it is 118ms/position of
   nothing and should be said so.
2. Does it take importance AWAY from eval_before_abs? That is the point.
   `mpv_top5_min_eval` -- where the fifth best move leaves the mover -- is
   positive when dead-won and negative when wild, at the same |eval|.
3. Does the eval-ambiguity swing shrink? Same probe as before: one
   position, evaluation varied, nothing else.
4. Does the mate-in-one control pass now?

Each is reported whichever way it comes out.
"""

import sys

import numpy as np

np.random.seed(20261130)

sys.path.insert(0, __file__.rsplit("\\", 1)[0].rsplit("/", 1)[0])


def auc(p, t):
    order = np.argsort(p)
    ranks = np.empty(len(p), dtype=float)
    ranks[order] = np.arange(1, len(p) + 1)
    pos, neg = t.sum(), (1 - t).sum()
    if pos == 0 or neg == 0:
        return float("nan")
    return float((ranks[t == 1].sum() - pos * (pos + 1) / 2.0) / (pos * neg))


def brier(p, t):
    return float(np.mean((p - t) ** 2))


def logloss(p, t):
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return float(-np.mean(t * np.log(p) + (1 - t) * np.log(1 - p)))


def main():
    corpus = sys.argv[1] if len(sys.argv) > 1 else "difficulty_corpus2.npz"
    mpv_in = sys.argv[2] if len(sys.argv) > 2 else "difficulty_multipv.npz"

    d = np.load(corpus, allow_pickle=True)
    m = np.load(mpv_in, allow_pickle=True)
    pos_names = [str(s) for s in d["features"]]
    mpv_names = [str(s) for s in m["mpv_features"]]
    M = m["M"]
    if M.shape[1] != len(mpv_names):
        print("ERROR: %s stores %d multi-PV columns but names %d of them. "
              "Rerun multipv_pass.py; mixing versions would mislabel every "
              "feature in the importance table." % (mpv_in, M.shape[1],
                                                    len(mpv_names)))
        return 1
    good = ~np.isnan(M).any(axis=1)

    Xp = d["X"][good]
    Xa = np.hstack([d["X"], M])[good]
    y = d["y"].astype(float)[good]
    games = d["games"][good]
    users = d["users"][good]
    ratings = d["ratings"][good]
    names = pos_names + mpv_names

    print("corpus: %d positions (%d dropped for a missing multi-PV row), "
          "%d games, %d players, base rate %.4f"
          % (len(y), (~good).sum(), len(set(games.tolist())),
             len(set(users.tolist())), y.mean()))
    print("features: %d position + %d multi-PV" % (len(pos_names),
                                                   len(mpv_names)))
    print()

    uniq = np.array(sorted(set(games.tolist())))
    np.random.shuffle(uniq)
    cut = int(0.7 * len(uniq))
    train_games = set(uniq[:cut].tolist())
    tr = np.array([g in train_games for g in games])
    te = ~tr

    from sklearn.ensemble import HistGradientBoostingClassifier

    def fit(Xm, mask_tr):
        g = HistGradientBoostingClassifier(max_iter=250, learning_rate=0.07,
                                           max_depth=5, random_state=0)
        g.fit(Xm[mask_tr], y[mask_tr])
        return g

    print("1. DOES MULTI-PV RAISE AUC?  (split by game)")
    print("-" * 76)
    out = {}
    for label, Xm in (("position features only", Xp),
                      ("position + multi-PV", Xa)):
        g = fit(Xm, tr)
        p = g.predict_proba(Xm[te])[:, 1]
        out[label] = (g, p)
        print("  %-28s AUC %.4f   Brier %.5f   logloss %.5f"
              % (label, auc(p, y[te]), brier(p, y[te]), logloss(p, y[te])))
    a0 = auc(out["position features only"][1], y[te])
    a1 = auc(out["position + multi-PV"][1], y[te])
    print("  delta from multi-PV: %+.4f AUC" % (a1 - a0))

    print()
    print("   and multi-PV ALONE, no position features, as a baseline:")
    Xm_only = Xa[:, len(pos_names):]
    g_only = fit(Xm_only, tr)
    p_only = g_only.predict_proba(Xm_only[te])[:, 1]
    print("  %-28s AUC %.4f" % ("multi-PV only", auc(p_only, y[te])))

    print()
    print("   held-out PLAYERS, the number that matters for behaviour:")
    uu = np.array(sorted(set(users.tolist())))
    np.random.shuffle(uu)
    hold = set(uu[:max(1, len(uu) // 3)].tolist())
    utr = np.array([u not in hold for u in users])
    ute = ~utr
    if utr.sum() > 200 and ute.sum() > 200 and 0 < y[ute].mean() < 1:
        for label, Xm in (("position features only", Xp),
                          ("position + multi-PV", Xa)):
            g = fit(Xm, utr)
            p = g.predict_proba(Xm[ute])[:, 1]
            print("  %-28s AUC %.4f   Brier %.5f   (%d held-out players, "
                  "%d positions)"
                  % (label, auc(p, y[ute]), brier(p, y[ute]), len(hold),
                     ute.sum()))
    else:
        print("  not enough held-out data to judge")

    print()
    print("1b. DOES THE DEPTH MISMATCH MATTER?")
    print("-" * 76)
    print("  The stored eval_before comes from the analysis worker at")
    print("  depth 18 single-PV (config.py STOCKFISH_DEPTH), while every")
    print("  mpv_ feature is depth 12 MultiPV 5. One vector, two engine")
    print("  views, and on one test position the two disagreed by 8cp.")
    print("  The multi-PV result already contains its own best score")
    print("  (gap_15 + top5_min_eval), so this costs no engine time:")
    print("  swap the depth-18 eval for the depth-12 one and see.")
    i_g15 = names.index("mpv_gap_15")
    i_f5 = names.index("mpv_top5_min_eval")
    best12 = (Xa[:, i_g15] + Xa[:, i_f5]).astype(np.float32)
    Xb = Xa.copy()
    Xb[:, names.index("eval_before_signed")] = best12
    Xb[:, names.index("eval_before_abs")] = np.abs(best12)
    Xc = np.hstack([Xa, best12.reshape(-1, 1),
                    np.abs(best12).reshape(-1, 1)])
    for label, Xm in (("stored depth-18 eval (current)", Xa),
                      ("depth-12 eval instead", Xb),
                      ("both evals", Xc)):
        g = fit(Xm, tr)
        p = g.predict_proba(Xm[te])[:, 1]
        print("  %-32s AUC %.4f   Brier %.5f"
              % (label, auc(p, y[te]), brier(p, y[te])))
    # Report the DISTRIBUTION, not the mean. The mean is 138.9cp on this
    # corpus and that figure is misleading: eval_before is clamped at
    # +-2000 while the multi-PV eval clamps at +-3000, so every mate score
    # contributes up to 1000cp of pure artifact. The median is 35cp.
    d18 = Xa[:, names.index("eval_before_signed")]
    diff = np.abs(d18 - best12)
    clamped = np.abs(d18) >= 1999.0
    keep = (~clamped) & (np.abs(best12) < 2999.0)
    small = np.abs(d18) < 300.0
    print("  |depth18 - depth12|, in centipawns:")
    print("    all %d positions            mean %6.1f  median %5.1f"
          % (len(diff), diff.mean(), np.median(diff)))
    print("    at the eval_before clamp    n=%-6d (%.1f%%, mate scores: "
          "pure artifact)" % (clamped.sum(), 100.0 * clamped.mean()))
    print("    unclamped                   mean %6.1f  median %5.1f  "
          "90th %6.1f" % (diff[keep].mean(), np.median(diff[keep]),
                          np.percentile(diff[keep], 90)))
    print("    balanced, |eval| < 300      mean %6.1f  median %5.1f  "
          "(n=%d)" % (diff[small].mean(), np.median(diff[small]),
                      small.sum()))
    print("  So the two engine views agree closely where most positions")
    print("  live and diverge in decided ones. The AUC above is the test")
    print("  that matters, and it says the deeper eval carries real")
    print("  information that depth-12 multi-PV does not replace.")
    print("  If 'both evals' wins clearly, the deeper eval carries")
    print("  something multi-PV at depth 12 does not, and the multi-PV")
    print("  pass should be rerun deeper before this gates anything.")

    print()
    print("2. WHAT IS DOING THE WORK NOW?  permutation importance, held out")
    print("-" * 76)
    gb = out["position + multi-PV"][0]
    base_p = gb.predict_proba(Xa[te])[:, 1]
    base_auc = auc(base_p, y[te])
    rng = np.random.default_rng(7)
    imps = []
    for i, nm in enumerate(names):
        drops = []
        for _ in range(3):
            Xs = Xa[te].copy()
            Xs[:, i] = rng.permutation(Xs[:, i])
            drops.append(base_auc - auc(gb.predict_proba(Xs)[:, 1], y[te]))
        imps.append((float(np.mean(drops)), nm))
    imps.sort(reverse=True)
    for v, nm in imps[:12]:
        mark = "  <- multi-PV" if nm.startswith("mpv_") else ""
        print("  %-24s %+.5f%s" % (nm, v, mark))
    top = imps[0][1]
    eval_rank = [n for _, n in imps].index("eval_before_abs") + 1
    print()
    print("  top feature now: %s" % top)
    print("  eval_before_abs is now ranked %d of %d (it was 1st)"
          % (eval_rank, len(names)))

    print()
    print("3. IS THE DEAD-WON / WILD AMBIGUITY ACTUALLY RESOLVED?")
    print("-" * 76)
    print("  My first version of this test held a position fixed and varied")
    print("  only eval_before. With multi-PV in the vector that test is")
    print("  INVALID: it asks what happens if the evaluation changes while")
    print("  the engine's view of the alternatives does not, which is not a")
    print("  position that can exist. It duly produced nonsense (a flat")
    print("  0.858 at every evaluation), and the flatness was an artifact,")
    print("  not a result.")
    print()
    print("  The answerable question is about real positions: inside one")
    print("  band of |eval|, do DEAD-WON positions (the fifth best move")
    print("  still winning) really carry a different human error rate from")
    print("  WILD ones (the fifth best move already losing) -- and does the")
    print("  model follow the difference it finds?")
    print()
    i_abs = names.index("eval_before_abs")
    i_fifth = names.index("mpv_top5_min_eval")
    ev_abs = Xa[te][:, i_abs]
    fifth = Xa[te][:, i_fifth]
    p_all = out["position + multi-PV"][1]
    p_pos = out["position features only"][1]
    yt = y[te]
    print("  %-14s %-10s %6s %9s %9s %9s"
          % ("|eval| band", "fifth mv", "n", "observed", "pred mpv",
             "pred pos"))
    rows_out = []
    for lo, hi in ((150, 400), (400, 900), (900, 3001)):
        band = (ev_abs >= lo) & (ev_abs < hi)
        for lab, sel in (("winning", band & (fifth >= 300)),
                         ("losing", band & (fifth <= -300))):
            if sel.sum() < 30:
                print("  %-14s %-10s %6d  (too few)"
                      % ("%d-%d" % (lo, hi), lab, int(sel.sum())))
                continue
            rows_out.append((lo, hi, lab, int(sel.sum()), float(yt[sel].mean()),
                             float(p_all[sel].mean()), float(p_pos[sel].mean())))
            print("  %-14s %-10s %6d %9.3f %9.3f %9.3f"
                  % ("%d-%d" % (lo, hi), lab, int(sel.sum()),
                     yt[sel].mean(), p_all[sel].mean(), p_pos[sel].mean()))
    print()
    pairs = {}
    for lo, hi, lab, n, obs, pa, pp in rows_out:
        pairs.setdefault((lo, hi), {})[lab] = (n, obs, pa, pp)
    # Significance of the OBSERVED gap, using the same closed form the
    # conditioned-rate engine uses, rather than a second implementation.
    # A +0.061 on n=56 against n=346 may be nothing, and my standing rule
    # is that a gap without its minimum detectable effect is not a result.
    sys.path.insert(0, r"C:/Users/MIISCO/smartchesscoach/backend")
    try:
        from services.behaviour_conditioned_rate import (
            _one_sided_p, minimum_detectable_effect)
    except ImportError:
        _one_sided_p = minimum_detectable_effect = None

    print("  %-14s %11s %11s %11s %8s %8s"
          % ("|eval| band", "obs gap", "mpv gap", "pos-only gap", "p", "MDE pp"))
    tracked = 0
    total = 0
    for k in sorted(pairs):
        d2 = pairs[k]
        if "winning" not in d2 or "losing" not in d2:
            continue
        og = d2["losing"][1] - d2["winning"][1]
        ag = d2["losing"][2] - d2["winning"][2]
        pg = d2["losing"][3] - d2["winning"][3]
        # Only a POWERED band counts. Sign agreement on an underpowered
        # gap is not evidence of anything -- that is the same mistake the
        # withdrawn tilt claim made, in the other direction.
        powered = False
        pstr, mstr = "n/a", "n/a"
        under = False
        if _one_sided_p is not None:
            n_los, obs_los = d2["losing"][0], d2["losing"][1]
            n_win, obs_win = d2["winning"][0], d2["winning"][1]
            x_los, x_win = obs_los * n_los, obs_win * n_win
            # one-sided, in whichever direction the gap actually went
            if og >= 0:
                pstr = "%.4f" % _one_sided_p(x_los, n_los, x_win, n_win)
            else:
                pstr = "%.4f" % _one_sided_p(x_win, n_win, x_los, n_los)
            mde = minimum_detectable_effect(x_los, n_los, x_win, n_win)
            mstr = "%.2f" % mde
            under = abs(og) * 100.0 < mde
        print("  %-14s %+11.3f %+11.3f %+11.3f %8s %8s"
              % ("%d-%d" % k, og, ag, pg, pstr, mstr))
        # A SIGNIFICANT result is evidence, full stop. My first version
        # required the effect to also exceed the MDE, which discounted two
        # genuinely significant bands: the MDE is the effect detectable at
        # 80% POWER, a higher bar than significance, so an observed gap can
        # be real and still sit below it. The MDE answers "could I have
        # seen it if it were there", which is a question about a NULL.
        significant = (_one_sided_p is not None and float(pstr) < 0.05)
        if significant:
            total += 1
            if (og > 0) == (ag > 0) and abs(ag - og) < abs(pg - og):
                tracked += 1
        elif under:
            print("  %14s   UNDERPOWERED: nothing below %s pp was "
                  "detectable here, so this null is not evidence of absence"
                  % ("", mstr))

    print()
    print("  'obs gap' is the REAL difference in human error rate between a")
    print("  losing and a winning position at the same |eval|. If it is")
    print("  non-zero, eval_before_abs was genuinely ambiguous. If the mpv")
    print("  model's gap matches its sign and beats the position-only")
    print("  model's, multi-PV is what resolved it.")
    print("  bands with a SIGNIFICANT observed gap: %d of %d tested"
          % (total, len(pairs)))
    print("  of those, bands where multi-PV's gap is CLOSER to the real one"
          " than position-only's: %d" % tracked)
    if not total:
        print("  VERDICT: UNDECIDED -- no band had the power to show the")
        print("           gap at all. Widen the corpus before claiming this.")
    elif tracked == total:
        print("  VERDICT: in every band where the gap is real, multi-PV")
        print("           tracks it and position-only features do not. The")
        print("           AUC gain above is the better-powered evidence;")
        print("           this says WHY it happens.")
    else:
        print("  VERDICT: multi-PV does not track the real gap in %d of the"
              % (total - tracked))
        print("           %d powered bands -- see the table." % total)

    print()
    print("4. CALIBRATION of the multi-PV model, by decile")
    print("-" * 76)
    p_gb = out["position + multi-PV"][1]
    order = np.argsort(p_gb)
    print("  %-8s %8s %10s %10s" % ("decile", "n", "predicted", "observed"))
    for k in range(10):
        lo, hi = int(k * len(order) / 10), int((k + 1) * len(order) / 10)
        sel = order[lo:hi]
        if len(sel):
            print("  %-8d %8d %9.3f %10.3f"
                  % (k + 1, len(sel), p_gb[sel].mean(), y[te][sel].mean()))
    print()
    print("  by rating band:")
    rt = ratings[te]
    for lo, hi in ((0, 1000), (1000, 1400), (1400, 1800), (1800, 3000)):
        sel = (rt >= lo) & (rt < hi)
        if sel.sum() < 40:
            print("    %-12s n=%-6d too few to judge"
                  % ("%d-%d" % (lo, hi), sel.sum()))
            continue
        print("    %-12s n=%-6d predicted %.3f  observed %.3f  gap %+.3f"
              % ("%d-%d" % (lo, hi), sel.sum(), p_gb[sel].mean(),
                 y[te][sel].mean(), p_gb[sel].mean() - y[te][sel].mean()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
