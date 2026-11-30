# Concept detectors — first validation pass

Sample: 120 analysed games, 4,457 user moves, every detector invoked directly
so abstention is counted rather than hidden by the runner.
Harness: `teaching_out/concept_detector_audit.py`. Read-only.

**Verdict: none of the 48 leaves `RUNTIME_UNVALIDATED`.** Reasons below are
specific and each names what would change it.

---

## 1. Exact split, correcting the earlier report

| | count |
|---|---|
| fired with BOTH outcomes | **6** |
| fired applied-only | 17 |
| fired wrong-only | 0 |
| silent | 25 |
| **total** | **48** |

The earlier report said "22 firing, 16 applied-only, five with a failure side"
and then listed four. Three of those figures were wrong. The correct split is
above; 23 fired, 6 have a failure side. The arithmetic was caught by Mohit,
not by me, which is why the harness now prints the four buckets and their sum.

| detector | applied | wrong | miss rate |
|---|---|---|---|
| coached_development | 149 | 24 | 13.9% |
| opening_center | 109 | 13 | 10.7% |
| endgame_king_centralization | 43 | 8 | 15.7% |
| opening_castling | 31 | 5 | 13.9% |
| endgame_opposition | 5 | 2 | 28.6% |
| defend_fried_liver | 2 | 1 | 33.3% |

## 2. Why the 25 silent ones are silent

Every one was **invoked 4,457 times with zero errors**. So this is genuine
abstention — the position type did not arise, or the detector's own
eligibility test refused it. It is not an invocation failure, not an
authorization suppression, not a persistence failure, and not an exception
being swallowed. 20 of the 25 are `endgame_curriculum__*` entries that need a
specific endgame class; a 120-game sample of mixed play is the wrong corpus
for them, and targeted fixtures are the right instrument, not more games.

## 3. Does the concept explain the error? Mostly not

`cp_loss >= 100` establishes that a mistake happened. It does not establish
that **this concept** was the mistake. Cross-checking each miss against the
independently derived `cognitive_gap` on the same move:

| detector | misses | gap distribution | reading |
|---|---|---|---|
| **coached_development** | 24 | king_safety 8, piece_safety 7, opening_knowledge 5, none 3 | **fails.** 63% are the player hanging a piece or exposing a king, relabelled "you failed to develop" |
| opening_center | 13 | opening_knowledge 11, king_safety 2 | 85% consistent — the most promising of the six |
| endgame_king_centralization | 8 | endgame_technique 5, missed_tactic 2, none 1 | 63% consistent, n too small |
| opening_castling | 5 | opening_knowledge 2, king_safety 2, piece_safety 1 | 2 of 5, n far too small |
| endgame_opposition | 2 | endgame_technique 1, none 1 | n=2 |
| defend_fried_liver | 1 | none 1, **cp_loss 49** | fired below the 100 floor |

This is the skewer failure in a different costume: a true board fact
(development was incomplete) attached to an error it did not cause.

## 4. The systemic defect underneath it

| | count |
|---|---|
| detectors accepting `cp_loss`, so capable of being gated | **5 of 48** |
| files calling `missed_is_allowed` | 2 (plus the gate module itself) |
| detectors that can emit a miss with **no mistake floor** | **43** |

The five gated: `coached_development`, `endgame_king_centralization`,
`opening_castling`, `opening_center`, `opening_development_with_tempo`.

So `defend_fried_liver` firing a miss at 49cp is not an anomaly — it is the
default behaviour of 43 detectors. An earlier claim of mine, that passing
`cp_loss` fixed the applied-only asymmetry, holds for five detectors and not
for the set.

## 5. What each needs before promotion

| detector | blocker | what changes it |
|---|---|---|
| coached_development | misses do not explain the error | require the move's own gap to be in the concept's family, or drop the miss branch and keep it applied-only |
| opening_center | n=13 | more sample; then hard negatives |
| endgame_king_centralization | n=8 | more sample |
| opening_castling | n=5, 2 of 5 consistent | more sample; same family check as development |
| endgame_opposition, defend_fried_liver | ungated, n<=2 | route through `missed_is_allowed` first |
| the other 42 | no mistake floor | accept `cp_loss`, call the gate |
| the 17 applied-only | no failure side | an applied-only detector evidences demonstrated ability; it cannot establish weakness or mastery, and must never feed a mastery score |
| the 25 silent | wrong corpus | targeted positive and negative fixtures |

## 6. What this pass did not do

No precision or recall figure here is independent: the `cognitive_gap`
cross-check is another ChessGuru output, so agreement between them bounds
consistency, not correctness. No held-out set was used. No hard negatives or
near-miss fixtures were built. Those are required before any id leaves
`RUNTIME_UNVALIDATED`, and none has.
