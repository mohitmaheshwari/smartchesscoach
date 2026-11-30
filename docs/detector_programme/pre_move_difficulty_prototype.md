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

---

# Second pass: engine multi-PV

2026-11-30, same day. Section 2 asked the measurement to "identify all
sound alternatives, not merely the single best engine move". The first pass
did not, and the benchmark showed the damage. This pass adds it:
`backend/scripts/difficulty/multipv_pass.py`, 13 features at depth 12,
MultiPV 5. Measured 47.8 ms/position across 6 worker processes, 642s for
13,431 positions, 100% extracted.

## A structural fix first

The first corpus never stored its FENs, so **any** new feature meant
re-running Maia over everything. `difficulty_corpus.py` now stores them.
This pass therefore cost no Maia time at all.

## The features, and the one that matters

The separator is `mpv_top5_min_eval` — where the FIFTH best move leaves
the mover. Verified on positions where the answer is known:

| position | sound_n | top5_min_eval | mate_for |
|---|---:|---:|---:|
| dead-won, Q+R up | 5 | **+2993** | 1 |
| already lost, every move equally bad | 5 | **−874** | 0 |

Same large absolute evaluation, opposite sign. That is the distinction
`eval_before_abs` cannot make by construction.

## Does it earn its 48ms?

| | AUC | Brier | log loss |
|---|---:|---:|---:|
| position features only | 0.7080 | 0.13496 | 0.42677 |
| **position + multi-PV** | **0.7782** | **0.12487** | **0.39700** |
| multi-PV alone, no position features | 0.7146 | | |

**+0.0702 AUC.** For comparison, Maia was worth +0.030. On **held-out
players** — the number that matters, because the behavioural work needs a
model that generalises to someone it has never seen — 0.7034 to **0.7644**,
a gain of +0.061 that survives the stricter split.

Multi-PV alone, with no position features at all, already beats the full
first-pass model (0.7146 against 0.7080).

## What is doing the work now

| feature | permutation importance |
|---|---:|
| `mpv_gap_15` | **+0.11611** |
| `mpv_top5_min_eval` | +0.03562 |
| `maia_entropy` | +0.03455 |
| `eval_before_signed` | +0.03078 |
| `mpv_gap_12` | +0.01826 |
| `eval_before_abs` | +0.01633 |

`eval_before_abs` has gone from **1st of 15 to 7th of 28**, and the top
feature is now the spread of the top five engine moves, at three times the
importance of anything else. That is the defect closing.

## Was the ambiguity real? One band says yes, two cannot tell

My first version of this test held a position fixed and varied only
`eval_before`. **With multi-PV in the vector that test is invalid**: it asks
what happens when the evaluation changes while the engine's view of the
alternatives does not, which is not a position that can exist. It returned
a flat 0.858 at every evaluation and I nearly reported the flatness as a
result. It was an artifact of an impossible question.

The answerable question is about real positions. Inside one band of
absolute evaluation, do dead-won positions (fifth best move still winning)
carry a different human error rate from wild ones (fifth best already
losing)?

| abs eval | observed gap | multi-PV model | position-only | p | MDE |
|---|---:|---:|---:|---:|---:|
| 150-400 | +0.061 | +0.077 | **−0.069** | 0.209 | 15.48pp |
| **400-900** | **+0.079** | +0.039 | +0.007 | **0.0005** | 5.78pp |
| 900-3001 | −0.032 | −0.090 | −0.076 | 0.211 | 8.44pp |

**One band of three is powered.** In it the gap is real — losing positions
at the same absolute evaluation carry 7.9pp more human error, p=0.0005 —
and the position-only model read +0.007, effectively blind, while multi-PV
read +0.039 with the right sign.

The other two bands are directionally interesting and **not evidence**. The
150-400 band is the tempting one: position-only has the sign *backwards*
there (−0.069 against an observed +0.061), which would be the cleanest
illustration of the ambiguity in the whole document. Its MDE is 15.48pp, so
nothing that size was detectable and the number means nothing. Quoting it
would be the withdrawn tilt claim run in reverse.

The AUC gain is the better-powered evidence that multi-PV helps. This table
only says *why*.

## Calibration

Middle deciles track well; both ends do not.

| decile | predicted | observed |
|---|---:|---:|
| 1 | 0.003 | 0.019 |
| 5 | 0.100 | 0.121 |
| 8 | 0.261 | 0.268 |
| 10 | **0.586** | **0.483** |

By rating band the gaps are +0.003 / −0.006 / +0.006 / +0.020, better than
the first pass. But the top decile is **over-confident by 10pp** and the
bottom under-predicts by a factor of six on tiny absolute numbers. So the
sound use is unchanged and is now better supported: slice-level adjustment
in aggregate, not a per-position claim, and in particular not a confident
per-position claim at the top of the range.

## Corpus: 31 players was my sampling, not the data

`find().limit()` takes natural order, which is whatever was imported first,
and the three largest accounts hold 2,421 / 1,814 / 1,767 games. **59
players** have analysed games — 21,438 of them, 47 players with 20 or more
and 43 with 50 or more. The selection is now stratified per player,
round-robin.

59 is a hard ceiling, not a choice. No corpus from this database can have
more players than that, and it should be stated whenever a held-out-player
number is quoted.

## Section 5 controls, rebuilt on real positions

`controls_only.py` is superseded and marked as such. **Four of its six
fixtures were mislabelled by me**, not by the model: the "forced" one had
zero legal moves, the "sharp" one is easy by the actual definition
(probability of error, not sharpness), the "wild" one is a lost position
where five moves are equally bad, and the mate fixture was handed an
evaluation of 9000 that I supplied myself.

`real_controls.py` replaces it. The Lichess puzzle corpus holds 4,423,645
rows, each with a Glicko `rating` earned from real human attempts — an
empirical measurement of how often humans fail in that position, from
outside ChessGuru entirely. Section 2 forbids counting agreement with our
own detectors as independent correctness; this is the opposite of that.

It validates the **ordering**, not the level: every puzzle contains a
decisive tactic and the solver knows one is there, which an in-game player
does not, so a rank correlation is the honest statistic.

Field types were checked rather than assumed, and I had them wrong. I wrote
that `rating` is a string; it is an **int**, and my own inspection script
had wrapped every value in `str()`. The consequence was worse than a slow
query: a `{"rating": {"$gte": "600"}}` filter matches **nothing**, because
BSON does not compare a string against an int field, so every band would
have come back empty and the control would have reported on an empty
sample. `moves` and `themes` are real lists too, so the `ast.literal_eval`
was also wrong. There is an index on `rating`.

## Structural no-leakage guarantee, now tested

`backend/tests/test_multipv_features.py`. `multipv_features` accepts
exactly `{fen, engine}` and the test asserts that set, so no outcome can
reach a feature by construction — the same guarantee the primitives have.
The stub-engine tests also catch an out-of-order multi-PV reply, which
would silently corrupt every gap feature.

The first version of that test parsed the function source counting commas,
miscounted the ones inside `min()` calls, and failed correct code. A
process check that is wrong about correct code is worse than no check.

## Next

- The two underpowered bands need the wide corpus to settle.
- `real_controls.py` has not been run yet.
- Reference rating, still open: a fixed reference (1500) for the
  cross-player question "is this position hard", the player's own band for
  the within-player question "does he err more than expected for him".
  These are different quantities and I am building both.

---

# Third pass: the wide corpus, 57 players

2026-11-30. 40,889 positions from 1,254 games, **57 players**, base error
rate 0.1742. Multi-PV extracted 40,889 of 40,889, 100%, in 2,501s across 8
workers. The 13,431-position numbers above were measured before the
reproducibility fix, so these supersede them.

## Multi-PV holds up, and the player split now matters not at all

| | AUC | Brier |
|---|---:|---:|
| position features only | 0.7217 | 0.13230 |
| **position + multi-PV** | **0.7795** | **0.12259** |
| multi-PV alone | 0.7342 | |

+0.058 AUC. And the stricter test, 19 held-out players over 14,850
positions: position-only 0.7256, **position + multi-PV 0.7793** — the same
as the by-game figure to three decimals. On 28 players there was a 0.02 drop
between the two splits; on 57 there is none. **The model is not learning
players.**

## Calibration is now essentially exact

| decile | predicted | observed |
|---|---:|---:|
| 1 | 0.005 | 0.007 |
| 5 | 0.112 | 0.123 |
| 8 | 0.262 | 0.249 |
| 10 | **0.500** | **0.514** |

By rating band: **−0.008 / −0.001 / +0.000 / −0.008**.

This retires a limitation I stated earlier. On the narrow corpus the top
decile predicted 0.586 against an observed 0.483 — over-confident by 10pp —
and I used that to rule out per-position use. With three times the data it
is 0.500 against 0.514, under by 1.4pp, and every decile lands within
0.014. The over-confidence was a sample-size artifact of my own corpus, not
a property of the model.

Per-position use is still not sound, but the reason is now only
discrimination: at AUC 0.78 the ordering is wrong often enough that calling
one particular move hard would be wrong roughly a quarter of the time. That
is a weaker objection than a calibration failure, and it is the honest one.

## The ambiguity is real in every band. Multi-PV fixes two of three

| `\|eval\|` | n | observed gap | multi-PV | position-only | p | MDE |
|---|---:|---:|---:|---:|---:|---:|
| 150-400 | 1,288 | +0.066 | +0.052 | **−0.053** | 0.0342 | 8.60pp |
| 400-900 | 2,950 | +0.030 | +0.018 | **−0.005** | 0.0161 | 3.44pp |
| 900-3001 | 1,051 | **−0.091** | −0.052 | −0.079 | 0.0001 | 5.82pp |

All three are significant now, where only one was on 13,431 positions.

**The decisive finding is that the sign inverts.** Below 900cp, the losing
position carries more human error than the winning one at the same absolute
evaluation. Above 900cp it reverses: dead-won positions run 0.221 against
0.130 for lost ones, because a player who is already lost has little left
to throw away while a player who is winning by a queen still can. One
feature value, opposite error rates, decided by something
`eval_before_abs` cannot see. That is the ambiguity, demonstrated rather
than argued.

And position-only features do not merely miss it — in both lower bands
they get the sign **backwards**, reading −0.053 and −0.005 where the truth
is +0.066 and +0.030.

**But multi-PV loses the top band.** At 900-3001 the real gap is −0.091;
position-only reads −0.079 and multi-PV reads −0.052, so position-only is
closer. Multi-PV understates the most extreme case. The claim that
survives is "multi-PV resolves the ambiguity in 2 of 3 bands, including
both where position-only has the sign wrong", not "multi-PV resolves the
ambiguity".

### A fault in my own test, found by this run

Two of these bands were reported UNDERPOWERED on the previous run. They
were not. My gate required the observed effect to exceed the minimum
detectable effect before counting a result, and **that is the wrong test
for a positive finding**: the MDE is the effect detectable at 80% power,
a strictly higher bar than significance, so a real effect can be
significant and still sit below it. The MDE answers "could I have seen it
if it were there", which is a question about a NULL.

So the standing rule stands as written — a null needs its power — and I
had over-applied it to positives, suppressing two true results. Fixed: a
positive is judged by its p-value, the MDE is printed for context, and
only a non-significant band can be called underpowered.

## And a correction to the previous section

On 13,431 positions, carrying both evals won (0.7817 against 0.7782). On
40,889 it does not: stored depth-18 alone 0.7795, both 0.7791, depth-12
alone 0.7716. The "both wins" result was inside the noise of the smaller
corpus. `mpv_best_eval` was added on the strength of it and is kept, since
it costs nothing and does no harm, but the claim that the two evals carry
complementary information is **withdrawn**. What survives is the one-sided
part: the depth-18 eval beats the depth-12 one by 0.008, so a depth-12
multi-PV best score is not a substitute for the stored analysis.

The eval disagreement on this corpus: mean 136.6cp, median 32.0cp; 7.1% of
positions sit at the clamp; unclamped median 25.0cp; balanced positions
(56% of the corpus) median 10.0cp.

## What is doing the work

| feature | importance |
|---|---:|
| `mpv_gap_15` | **+0.10153** |
| `maia_entropy` | +0.04284 |
| `eval_before_signed` | +0.02156 |
| `move_number` | +0.01818 |
| `mpv_gap_12` | +0.01794 |
| `eval_before_abs` | +0.01307 |

`eval_before_abs` is 6th of 30, and the spread of the top five engine moves
dominates at more than twice anything else. `mpv_top5_min_eval`, which I
expected to be the main separator, is only 7th (+0.01002) — the gap carries
it instead. My mechanism was right and my choice of which feature would
express it was wrong.

---

# The independent control: measured against real human difficulty

2026-11-30. This is the test that decides whether the model learned
something true about positions or only learned to agree with our own
Stockfish. Section 2 forbids counting agreement with ChessGuru detectors as
independent correctness, so the yardstick comes from outside: the Lichess
puzzle corpus in our own database, 4,423,645 rows, each carrying a Glicko
`rating` earned from real human attempts. That rating IS a measurement of
how often humans go wrong in that position, and nothing in it comes from
our code.

The player rating is held at a fixed reference of 1500 for every puzzle, so
the answer is about positions rather than about who is playing. Positions
are scored with the WEAKER of the two eval sources (depth-12, which lost to
depth-18 by 0.008 AUC), which works against the model: a pass is therefore
meaningful, while a failure would have been ambiguous.

## The result: PASS

| puzzle Elo | n | predicted P(error) | median |
|---|---:|---:|---:|
| 600-1000 | 200 | 0.202 | 0.179 |
| 1000-1300 | 200 | 0.283 | 0.258 |
| 1300-1600 | 200 | 0.360 | 0.353 |
| 1600-1900 | 200 | 0.368 | 0.368 |
| 1900-2200 | 200 | **0.401** | 0.419 |

**Monotone across the whole range, and the prediction doubles.** Spearman
rho **+0.3796** on n=1000; at that sample the standard error is about
0.032, so this is roughly twelve standard errors from zero.

The model was never shown a puzzle, never shown a Lichess rating, and was
trained only on our own games. It orders positions the way millions of
human attempts order them.

## The named controls

Overall mean across the sample is 0.323.

| control | n | P(error) | want | |
|---|---:|---:|---|---|
| mate in one | 191 | **0.188** | LOW | PASS |
| hanging piece, human Elo under 1300 | 29 | 0.164 | LOW | PASS |
| a quiet move is required | 24 | **0.418** | HIGH | PASS |
| hardest band present, 1900+ | 200 | 0.401 | HIGH | PASS |

**The mate control is the one that matters.** On my hand-made fixture it
FAILED, reading 0.214 against a 0.181 base rate, and that failure is what
sent me to multi-PV in the first place. On 191 real mate-in-one positions
it reads 0.188 against a 0.323 mean — comfortably the easiest thing in the
sample, which is what it should be. The earlier failure was my fixture,
which I had handed an evaluation of 9000.

And "a quiet move is required" comes out hardest, which is the behaviour
the definition wants: a position whose answer is neither a check nor a
capture is exactly where a human looks past it.

## Three faults in the controls themselves, all mine

**1. Two of the controls were one control.** `mateIn1` and `oneMove` are
the same puzzles: 615,442 of 615,442 mateIn1 rows also carry oneMove, a
100% overlap. Reporting both looked like corroboration and was one result
printed twice. Split now, and "one move, not a mate" correctly returns
n=0.

**2. Our puzzle copy is truncated at 2200.** The highest rating present is
exactly 2200 and the lowest is 600, while Lichess's own set runs past
3000. My first run included a 2200-2500 band, which therefore held nothing
but puzzles rated exactly 2200 -- a pile-up at the ceiling -- and it read
0.393 against the 1900-2200 band's 0.403. That dip was the sole reason the
monotonicity check failed, and it was an artifact of a band that does not
exist. A 2500+ band returns zero rows before any reliability filter is
applied. **Difficulty above 2200 is untested here**, and that is a property
of our import, not of the filters.

**3. The "very long solutions" control was mis-specified.** `veryLong`
describes the whole solution LINE, while this model scores the single
decision it is handed, and a long combination often opens with a forced or
obvious move. "Longer solution therefore harder first move" does not follow
from the definition. It is left in place with the reason attached rather
than deleted, and the honest version of the same intuition is
rating-matched:

| puzzle Elo | long | short | gap |
|---|---:|---:|---:|
| 1300-1900 | 0.339 (n=153) | 0.380 (n=247) | **-0.041** |
| 1900-2200 | 0.395 (n=90) | 0.405 (n=110) | -0.010 |

At a fixed human difficulty a long solution is scored slightly EASIER, not
harder -- which is what the definition predicts, since the depth that makes
the puzzle hard is not in the decision the model sees. This is the same
error I made with the "sharp" fixture: confusing the character of a
position with the probability that a human errs in it.

## A reproducibility defect, caught by a control flipping

The mis-specified control read 0.320 on one run and 0.329 on the next, and
flipped FAIL to PASS, across two otherwise identical invocations. The cause
was mine: this script configured Stockfish with `Threads: 2`, where lazy
SMP is not deterministic, while the corpus the model trains on was built at
`Threads: 1`. So the control was both irreproducible AND searched its
positions differently from the training ones.

Pinned to one thread, two consecutive runs now produce byte-identical
output. A control that flips on a thread count was never decisive at n=54,
and this is the second reproducibility fault in this workstream after the
transposition table carrying between calls -- both from the engine session
rather than the code.

## Where the primitive now stands

Sound, for the job it has:

- Beats every baseline, AUC 0.7795 against 0.7217 without multi-PV.
- Generalises to unseen players with no loss at all, 0.7793 on 19 held out.
- Calibrated to within 0.014 in every decile and 0.008 in every rating
  band.
- **Orders positions the way real humans do**, rho +0.3796 against labels
  from outside ChessGuru.

Not sound, and the reason is now only one:

- Per-position claims. At AUC 0.78 the ordering is wrong often enough that
  calling one particular move hard would be wrong about a quarter of the
  time. This is no longer a calibration objection, which the wide corpus
  retired, and it is the honest remaining limit.
- Difficulty above puzzle-Elo 2200 is unmeasured, because our corpus stops
  there.
