# The 470-detector programme — scope

**Objective, in Mohit's words:** every detector in the Master Detector
Catalogue firing *and* answering accurately. Both conditions, together. Use
what already exists; build the rest.

**Status: DRAFT, awaiting signoff. No code starts from this document until
Mohit signs it.**

---

## 0. Existing surfaces audit

This section is mandatory and it blocks the rest. It is also the reason this
plan is a quarter of the size a naive reading of the catalogue suggests.

### 0.1 The catalogue, counted

470 detectors. Counted from the paste itself, twice, after an initial count of
460 proved wrong — sections 8 and 9 are bare lists rather than tables and were
silently dropped the first time.

| layer | detectors |
|---|---|
| L1 behavioural and psychological | 86 |
| L2 chess knowledge and skill | 184 (incl. 44 tactical motifs, 26 mate patterns) |
| L3 decision-making | 70 |
| L4 game performance | 72 |
| L5 learning and self-awareness | 33 |
| composite detectors and profiles | 25 |
| **total** | **470** |

Section 8 states each of its 44 motifs needs four abilities tracked
(recognition, execution, prevention, retention). Read literally that section
alone is 176.

### 0.2 What is built today

| | count |
|---|---|
| detectors with an id in the quality registry | 75 |
| of those, permitted to influence a caption or plan | **30** |
| of those, built but silenced (shadow) | **40** |
| disabled | 5 |
| distinct detector signals with stored per-player evidence | ~45 |

Verified in the live container 2026-11-30, and against a clean worktree at
`650c13cb` to confirm the 30 has not moved this week.

### 0.3 Four frameworks already exist, and each one generates dozens

**(a) The four-ability motif framework — already running on 5 motifs.**
`player_profiles` carries:
- `motif_recognition.by_game` — `available` vs `found` per motif, 994 games.
  That is **recognition with a denominator**.
- `motif_anticipation.by_game` — `faced` vs `allowed`, 654 games. That is
  **prevention with a denominator**.
- `motif_profile` — `made_sound` / `made_tunnel` / `got` / `sound_rate`. That
  is **execution**.
- Retention is not stored but is derivable from the existing by-game series.

Covered motifs: fork, pin, skewer, discovered, loose. 70 of 87 profiles carry
it. **So section 8 is not 176 builds. It is extending a working, denominated
framework from 5 motifs to 44.**

**(b) The behavioural trait method — built, proven, and documented.**
`services/behaviour_profile.py` with
`docs/behavioural_measurement_data_inventory.md`. A candidate must be stable
within a player across halves of their games *and* spread across players, with
a rising-bar test to tell a weak trait from noise, and a negative control.
Eight traits passed and are live on `/home` via `thinking_habits_card.py`.

**(c) The conditioning inputs — built, unused by any detector.**
`services/game_context_enricher.py` derives `opponent_rating`, `user_rating`,
`time_control_category` and has `opponent_strength_label(rating_gap)`. Nothing
in the behavioural layer conditions on any of them. This is the gap behind L1
group 1 (12) and L4 group 21 (23).

**(d) The two validity gates — built, never run.**
- Chess motifs: `scripts/build_opportunity_concept_review_packet.py`
  (2026-11-28) and the family of `build_*_promotion_packet.py` scripts.
- Behaviour: `scripts/build_blind_label_packet.py` and
  `scripts/score_blind_labels.py`. A packet was built on 2026-09-29 and again
  on 2026-10-18, zipped with answer keys, and **never sent or scored**.

### 0.4 Fifty-nine detectors are already measured and rejected

`docs/behavioural_measurement_data_inventory.md` carries a table headed *"The
fourteen that failed — do not rebuild these."*

| candidate | result | catalogue group |
|---|---|---|
| tilt (one blunder causing the next) | **0.18 — not real** | 4 |
| aggression | **0.23**, then **0.06** measured properly | 6 |
| comeback | flat — "saving lost games is the opponent's doing" | 3 |
| session fatigue | bounces 0.13 / 0.31 / 0.14 / 0.22 | 4 |
| too-passive | stable 0.58, spread **0.009** — everyone identical | 6 |
| punches up | only 7 players measurable | 1 |

Plus the negative control that matters most: after-a-loss failure rate
correlates 0.60 across halves and climbs as the bar rises — and a control on
games that did *not* follow a loss climbs identically. That correlation is
playing strength, not tilt.

Groups 1, 3, 4 and 6 total **58 detectors** (CG-01 12, CG-03 15, CG-04 15,
CG-06 16), counted from `data/detector_catalogue_v1.csv` on 2026-12-05.
This document said 59; the families total 58, and the figure is corrected
here rather than inherited. They are out of scope with evidence, not with
an opinion.

**Independently re-derived 2026-12-05, which is a cost this document should
have prevented.** A 64-player calibration of the 29 built behavioural rows
reached the same conclusion from scratch: 21 rows do separate players, but
they are only 8 independent signals (median pairwise r = +0.82), and
residualising general accuracy barely moved that (0.826). The CG-04 tilt
family is flat. That is this section's negative control again -- the shared
variance is playing strength, not a trait. Read section 0.4 before measuring
a behavioural candidate.

Also measured that day, and worth a second look before any delete: four rows
in the rejected families carry high between-player spread against their own
noise (CG-01-01, CG-01-03, CG-01-05, CG-01-08). The negative control still
explains them, so the rejection stands, but they should be retired with a
row-level note rather than struck as a family.

### 0.5 Decision: EXTEND, not PARALLEL

Nothing new gets its own measurement method. Every detector in this programme
enters through one of the four frameworks above, and the two existing validity
gates are what promote it. A fifth method would be a bug.

---

## 1. What it is

A programme that takes a catalogue of 470 wanted detectors and gets each one
to one of four honest end states: **speaking** to players, **firing** and
feeding the player profile without speaking, **rejected** with a measurement
that says why, or **deferred** because it needs something the product does not
yet collect.

The point is not 470 live sentences. It is that a player's profile is built
from hundreds of measured dimensions — so no two players look alike — while
only the dimensions that earned it are allowed to put words on a screen.

## 2. What the user sees

Nothing changes on screen in phase 1. Every detector promoted in phase 1 moves
from silent to permitted, and the surfaces that consume them already exist.

The visible end state, per the catalogue's own closing page, is a player
profile that answers five questions:

```
  What kind of chess player am I?
  Why do I keep losing games?
  What stops me reaching the next rating level?
  What exactly should I practise today?
  Is my practice making me better?
```

Each answer is assembled from many firing detectors; each *sentence* in it
comes only from a promoted one.

## 3. In scope

**Phase 1 — promote what is already built.** 40 shadow ids. No new detector
code. Each gets: an evidence sample through its real render path, a graded
verdict, a negative control, a registry grade, tests, and a deploy.

**Phase 2 — extend the four frameworks.** In descending order of detectors per
hour of work:
- motif abilities from 5 motifs to 44 (framework (a)) — covers L2 section 8
- conditioning existing per-move facts on opponent strength, clock and streak
  (framework (c)) — covers L1 group 1, L4 group 21
- the trait method applied to new L1/L3 candidates that are not among the 58
  rejected (framework (b))
- composites, which are derived from other detectors and cost nothing new once
  their inputs exist (25 detectors)

**Phase 3 — the residue.** The individual builds that no framework covers,
in the layer order Mohit sets.

**Throughout:** every detector gets a discriminating-power number — variance
between players against variance within a player — because a dimension that
reads the same for everyone adds nothing to a profile however accurate it is.

## 4. Explicitly out of scope

- **The 58 rejected detectors** in groups 1, 3, 4 and 6. Re-deriving a
  documented no is the most expensive way to learn nothing.
- **Group 24, self-awareness and metacognition, 13 detectors.** The catalogue
  itself says these "require additional player interaction through quizzes,
  confidence ratings or post-game questions." That is a product feature first.
- **Coach-reviewed precision.** Grades in this programme are
  `model_reviewed`, not `coach_reviewed`. Mohit authorised model review on
  2026-11-30; the lock's standard is a human who knows chess and did not write
  the detector, and any grade here can be upgraded later without redoing the
  build.
- **Fixing delivery.** 21,363 notifications, 0 ever read. Named here because it
  bounds the value of everything above, and excluded because it is a separate
  piece of work.

## 5. Success criteria

| | |
|---|---|
| phase 1 | all 40 shadow ids resolved — promoted, or documented as rejected with the measurement. Zero left undecided. |
| phase 2 | motif abilities live for 44 motifs with `available`/`found` denominators; at least one trait conditioned on opponent strength |
| programme | every one of the 470 in a named end state, and a measured per-detector rate replacing the estimate in section 6 |
| the real test | two players at the same rating produce visibly different profiles, from firing detectors, without either profile containing an unpromoted sentence |

Not a success criterion: a count of promoted detectors. A detector promoted
without discriminating power is shelf clutter.

## 6. Open questions

**Q1. Does a profile trait need the same bar as a sentence on a card?**
Unresolved, and it is the largest single cost driver. "You tend to rush in
sharp positions" in a profile is a different risk from a card asserting "you
missed a fork here". If profile-grade can clear a lower bar, most of L1 opens
up. *Unblocking step: Mohit's decision.*

**Q2. Which layer first in phase 3?** *Unblocking step: Mohit picks, or
defaults to the order of the five closing questions.*

**Q3. What is the real per-detector rate?** Every estimate in this document is
a guess. *Unblocking step: measure it on phase 1 and replace section 3's
ordering with the measured figure.*

**Q4. Is the blind-label packet sent?** The behaviour half has no validity
evidence without it, and it is built and waiting. *Unblocking step: Mohit
sends it to a coach, or rules that model review stands in for it.*

## 7. Pre-code requirements

1. Mohit signs off on this document.
2. Q1 answered — the bar for profile-grade versus caption-grade.
3. The prod corpus is at a known schema. Satisfied: v25 backfill completed
   2026-11-30, `Errors: 0`, 768,804 writes, verified in the database.
4. The phase-1 list of 40 shadow ids is pinned so the scope cannot drift.
5. No concurrent deploy, and each promotion deploys through `deploy.sh` with
   its 8-check gate.
