# Pre-move difficulty — first prototype and benchmark

2026-11-30, against Mohit's ruling of the same day. His approved ordering:
train a human-error predictor **directly**, use the Maia distribution as a
**feature** rather than as the answer, benchmark against real baselines,
and adopt whatever wins.

Scripts: `backend/scripts/difficulty/`. They read the read-only connection
string from `CHESSGURU_RO_URI`; it is deliberately not in the repository.

## Corpus

**16,928 positions from 501 games**, base error rate **0.181**.

The target is `cp_loss >= 100` on the move actually played — §3 permits
exactly this, "historical human errors may be used as training targets and
validation labels, but never as input features for the same decision", so
the label is read once as `y` and never enters `X`.

Features are the position before the move plus the player's rating: Maia
top-1, entropy, top-3 mass, Gini; legal-move count; capture and check
fractions; `eval_before`; material; piece count; phase; in-check.

Cost: Maia runs at **12.8 ms/position, 281,000/hour** on one core, so the
full 768,804-position pass is **2.7 core-hours**.

## Benchmark, split by game

| | AUC | Brier | log loss |
|---|---:|---:|---:|
| constant (base rate) | 0.5065 | 0.14791 | 0.47213 |
| only legal_moves (best single) | 0.5701 | 0.14681 | 0.46869 |
| only maia_entropy | 0.5695 | 0.14655 | 0.46664 |
| only eval_before_abs | 0.5549 | 0.14786 | 0.47192 |
| logistic, all features | 0.6660 | 0.14083 | 0.44738 |
| **gradient boosting, all features** | **0.7151** | **0.13551** | **0.42676** |

**Does Maia earn its place?** Boosting with 0.7151, without 0.6849 —
**+0.030 AUC**; logistic +0.043. Real, reproducible in both families, and
not the dominant signal. Worth 12.8 ms.

**Held-out PLAYERS** (10 of 31 withheld, 7,649 positions): **AUC 0.6947**
against 0.7151 by game. A 0.02 drop, so it generalises to unseen players
rather than learning them. 31 players is a thin basis and the corpus should
be widened before this gates anything.

## Calibration — the property that decides how it may be used

| decile | predicted | observed |
|---|---:|---:|
| 1 | 0.016 | 0.017 |
| 5 | 0.165 | 0.156 |
| 10 | 0.428 | 0.397 |

By rating band the gaps are +0.012 / +0.002 / +0.017 / +0.030; by phase
+0.014 / +0.015 / −0.011.

**Sound use:** slice-level adjustment — "his error rate in winning
positions is 20% where the model expects 15%" — where calibration carries
and per-position noise averages out.

**Not sound:** "this particular move was a hard decision". At AUC 0.69 that
is wrong about a third of the time.

That partly answers my own errors-in-variables objection: with calibration
this good, aggregate adjustment is defensible even at modest
discrimination. Per-position use is not.

## §5 controls, and what they caught

| control | P(error) | verdict |
|---|---:|---|
| start position | 0.020 | pass |
| one legal move, forced | **0.009** | pass |
| mate in one, obvious | 0.214 | **fail** |
| sharp but forcing (Ng5 hits f7) | 0.030 | pass |
| quiet many-plan middlegame | 0.018 | fail (see below) |

**The outcome-leakage control passes structurally.** Four different played
moves from one position all return `0.030486` to six decimals. Not luck:
the played move, its cp_loss, the next position and the result are not
parameters of the feature extractor.

### Three of my own errors, found by the controls

1. My "forced move" fixture had **zero** legal moves — already checkmate,
   so the control never ran. With a real one-legal-move position the model
   returns **0.009**, so it handles forcedness correctly and my first
   explanation of the mate failure was wrong.
2. I labelled a sharp Italian position "high difficulty" and the model said
   0.030. The model is right and I was wrong: the definition measures
   **probability of error**, not sharpness, and a tactical position with
   one obvious forced reply is easy by that definition. "Critical" and
   "difficult" are different axes — conflating them is close to the mistake
   `is_critical` already makes.
3. Every hand-made middlegame fixture scored 0.018–0.052 against a 0.181
   base rate, including the one built to be hard. **Controls made of
   hand-built positions with invented engine evaluations cannot validate
   this model**, because I have no ground truth on whether my "many-plan"
   position is actually error-prone. The strong version uses real positions
   with real evaluations and observed human error rates — which is what the
   726,000 Lichess puzzle ratings are for.

### The real defect: `eval_before_abs` is ambiguous

Holding the position fixed and varying only the evaluation handed in:

| eval | P(error) |
|---:|---:|
| 0 | 0.034 |
| 300 | 0.124 |
| 1000 | 0.156 |
| 2000 | 0.214 |

A **six-fold swing** on one feature, which is why the mate fixture read as
hard — I handed it 9000. And permutation importance confirms
`eval_before_abs` is the **single most important feature** (+0.0187), ahead
of `maia_entropy` (+0.0113).

The model is not wrong about the corpus. Observed error rate by `|eval|`:

| band | n | observed |
|---|---:|---:|
| 0–50 | 4449 | 0.097 |
| 50–150 | 2780 | 0.198 |
| 150–400 | 3193 | **0.265** |
| 400–900 | 4759 | 0.188 |
| 900–2001 | 1747 | 0.201 |

Non-monotonic, and that is the problem: a large absolute evaluation covers
both a **wild** position where people blunder and a **dead-won** one where
they cannot. The feature cannot tell them apart, so the model inherits the
ambiguity.

## Next

Engine multi-PV, which §2 already asks for — "identify all sound
alternatives, not merely the single best engine move". Specifically: how
many moves are sound, the gap from best to second best, whether a forced
mate exists, whether the best move is the only one. Those disambiguate
dead-won from wild, and they are the features the mate control needs.

Then rebuild the control set on real positions, and widen the corpus beyond
31 players, before this primitive gates any detector.
