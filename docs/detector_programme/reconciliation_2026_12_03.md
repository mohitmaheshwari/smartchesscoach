# Reconciling the 72, and auditing the one assessment surface

2026-12-03. Everything below was measured against prod or the repo on
that date. Where something is inference it says so.

---

## 1. The 72 were never definition-blocked

Seventy-two catalogue rows were waived with the sentence

> needs an operational definition before an algorithm can be written

That sentence is the **last-resort bucket text** in
`backend/scripts/sync_detector_waivers.py`, emitted when no specific
blocker is recorded anywhere. It was being read as a finding. It was not
one.

`docs/detector_programme/active_diagnostic_pack/` holds a 355 KB
specification with a section for **every one of the 308 waived rows**.
All 72 are in it.

| | |
|---|---|
Rows with the full operational contract — canonical FIRE, canonical MUST NOT FIRE, build definition, **denominator**, exclusions, independent validation lead | **53** |
Rows with a canonical definition and an evidence route, but no declared eligible unit | **19** |
Rows actually blocked on a definition | **0** |

The 19 are the 18 `CG-23-*` training-effectiveness rows plus CG-22-11.
Their open question is narrow — what counts as an eligible attempt —
not what the concept means.

This is the **same failure as the clock, three days earlier**: a
generated fallback sentence hardened into a factual claim, because
nothing checks whether a waiver reason is *true*, only that one exists.

### What they actually need

`backend/data/detector_requirements.py` now records this per row, with
the binding dependency named and the evidence for its state.
Regenerate with `backend/scripts/reconcile_detector_requirements.py`.

| Binding constraint | Rows | State |
|---|---|---|
`AS` — the assessment surface | **37** | exists; never reached players |
`Q` — candidate quality | **16** | wiring and backfill |
`RISK` / `DIFF` — human difficulty | **14** | needs a calibrated model |
`TB` — tablebase | 3 | not installed on the server |
time | 2 | nothing missing; needs months |

Requirement classes, a row may carry several: detector 72, validation
72, contract accepted 53, data capture 42, assessment 40, shared
primitive 36, unit decision 19, longitudinal 19.

The plain-English page's **"needs a decision from you about what it
means" group went from 72 rows to 0.**

---

## 2. Q is built

`backend/services/candidate_quality.py`, 20 tests green against a real
Stockfish.

Why it was needed: `candidates` is stored on **14 of 24,574** analyses —
0.1 per cent of our-side moves, all written on one day in November.

**Correction to my first pass.** I said MultiPV was absent from the
engine wrapper. It is not: `stockfish_service.get_top_replies()` and
`get_candidate_lines()` already return mover-relative candidates keyed
by UCI. I had grepped `services/stockfish_service.py`, a path that does
not exist — the file is at the backend root — and read the silence as
absence. `from_candidate_lines()` now adapts their output instead of
duplicating the engine call.

What this module adds that those helpers do not: perspective guaranteed
via `score.pov()`, legality re-checked per candidate, an explicit
abstention carrying its reason, a stored schema keyed by UCI, and mate
kept **separate** from centipawns. That last one is a real defect in the
helper: `get_top_replies` calls `rel.score(mate_score=100000)`, so a
mate becomes a huge centipawn number and "how much better was the best
move" turns into arithmetic on a sentinel. `loss_of()` returns None
instead, and the adapter refuses a flattened mate by name.

Two hazards, both found in the stored data rather than reasoned about:

- **Perspective.** `eval_before` is **white-relative**; the legacy
  `candidates` entries are **mover-relative**. Checked on 24 legacy
  rows: 24 of 24 agree with mover-relative, 7 with white-relative.
  The new module is mover-relative throughout via python-chess
  `score.pov(board.turn)`, never by negating by hand. Three tests drive
  a fake engine reporting white-relative scores and assert the flip in
  both directions, so the sign is proved with no engine installed.
- **The legacy field contradicts its own row.** One stored row names
  `best_move` "d5" while ranking "Nf6" at −25 above "d5" at −29;
  another names "e4" best while listing "exd4" higher. The entries also
  carry only `move_san`. So that field is **refused by name**, and new
  data goes to a separate `candidate_quality` field.

Not wired into the analysis worker, not deployed. No detector reads it,
so no player-facing text can change.

### What a Q backfill costs

Measured on 60 real stored positions in the backend container (Debian
build, **no AVX2**, `nice -n 19`), multipv 8. The AVX2 build on the
server is about 2.7× faster, so these are an upper bound there.

| Depth | Per position | All 790,378 our-side moves | Criticals only (164,596) |
|---|---|---|---|
8 | 29.8 ms | 6.5 core-h | 1.4 core-h |
12 | 475.7 ms | 104.4 core-h | **21.7 core-h** |
16 | 3.82 s | 838.8 core-h | **174.7 core-h** |

**Depth matters and 12 is not safe for this.** `stockfish_service` sets
`PUNISHMENT_DEPTH = 18` for candidate work and records why: two moves
14cp apart at depth 12 — a coin flip — were 56cp apart at depth 18, with
a different move clearly best. Ranking alternatives *is* what Q is for,
so the shallow option is the one that quietly produces wrong answers.

So a full-corpus backfill at a defensible depth is a four-figure
core-hour job. Scoped to the **20.8 per cent** of our-side moves flagged
`is_critical`, it is affordable. That scoping is a judgement call, not a
measurement: a row asking "was something better available" on a
*non*-critical move would get no answer.

---

## 3. The assessment audit — and a correction to my own earlier claim

I previously told Mohit the proposed labs "rest on a delivery channel
measured not to work". That was too blunt. There are **three** surfaces
and they say different things.

### 3a. `diagnostic_sessions` — the one real cohort

50 sessions, **34 distinct players**.

| Status | Sessions |
|---|---|
in_progress (started, never finished) | 39 |
skipped (explicitly) | 4 |
abandoned | 4 |
complete | **3** |

- Sessions giving **zero answers: 22 of 50**
- **Median answers per session: 1**
- One of the 3 "complete" sessions has a single answer, so even
  "complete" is not a reliable label here.

**The finding that matters.** The diagnostic came in two eras:

| Era | Sessions | Median answers |
|---|---|---|
20 fixed puzzles (2026-05-24 → 09-10) | 26 | **0 of 20** |
later flow, `puzzle_ids` no longer written (07-19 → 12-03) | 24 | 1, and all 3 completions |

**Nobody ever finished a 20-item diagnostic.** 15 of those 26 sessions
produced zero answers; the furthest anyone got was 12. The only
completions came from the later flow.

**Correction, and Mohit's, not mine.** I wrote that this showed long
assessments get abandoned at item zero. It does not show that. The two
eras differ in more than length — different flow, different code,
different period, overlapping but not identical handful of accounts,
and n is tiny. The honest statement is narrower and still useful:

> The historical data **supports testing** a shorter assessment. It
> does **not establish** that length caused the abandonment.

Treating it as established would have been the same error as the
fallback sentence — a pattern read as a cause. What the data does rule
out is "players dislike assessments", because as section 3a-bis shows,
almost none of them were ever shown one.

Note on a false lead: the 24 sessions with an empty `puzzle_ids` are
**not** a technical defect. They carry answers — one has 26 — so the
field simply stopped being written. I nearly reported it as a bug.

### 3a-bis. Flags and visibility, verified on the live server

Asked for before drawing any conclusion about historical engagement.
Read from the running prod container over ssh, 2026-12-03:

| Flag | Prod value |
|---|---|
`BOARD_GEOMETRY_LEARNING` | **true** |
`PWC_BOARD_GEOMETRY` | **true** |
`HOME_REPLAY_DIAGNOSTIC_ENABLED` | **true** |
`DEV_MODE` | false |

`/api/training/geometry/catalog` on chessguru.ai returns **401**, so the
route is mounted in the deployed build, and `catalog()` returns its four
modules unconditionally — meaning the green entry card on
`/training/prescribed` renders for every authenticated user.

**So no conclusion about disinterest survives.** For the home
diagnostic there is a *second*, per-user gate at
`personal_curriculum.py:328-333`:
`users.feature_flags.home_replay_diagnostic.enabled` must be exactly
`True`.

| | |
|---|---|
Users total | 143 |
With ≥1 analysed game | 82 |
**Eligible** (a `destination_safety_exact` fire) | **68** |
Loaded `/home` after the feature shipped **and** eligible | 12 |
**Enrolled** in `home_replay_diagnostic` | **2** |
Ever saw it | **1** — `user_8b599930d7ef`, `is_reviewer: true` |

Eleven of the twelve eligible players who demonstrably loaded the home
page were never shown it, because they were never enrolled. **That is a
delivery defect, not disengagement**, and it is the correct reading of
the whole "nobody uses the assessment" story.

Two further things this settles:

- **The cohort mechanism already exists and already works at scale.**
  `feature_flags.personalized_game_review_coach` is enrolled for **50**
  users. The pilot rollout is therefore a flag grant, not a build.
- **Telemetry coverage is partial and must not be read as zero.**
  `product_events` holds rows for **23 of 143** users, and for only
  **16 of the 68** eligible ones. There is no impression event at all
  for the board-geometry entry card. So for most players, "no event" is
  missing telemetry.

And the home diagnostic's own start call requests `limit: 20` — the
same twenty-item shape — which is what the micro-assessment replaces.

### 3a-ter. By cohort — and ordinary players did engage

`backend/scripts/assessment_pilot_report.py`, run against prod
2026-12-03. Cohorts: academy (role `student` or an academy child id),
reviewer (`is_reviewer` or admin role), internal (`@chessguru.ai`),
ordinary.

**Eligible players (a `destination_safety_exact` fire):**

| Cohort | Eligible |
|---|---|
ordinary | **61** |
reviewer | 4 |
internal | 2 |
academy | 1 |
| **total** | **68** |

**Per-user enrolment, which is what actually gates delivery:**

| Flag | Enrolled | Of which ordinary |
|---|---|---|
`personalized_game_review_coach` | **50** | **46** |
`home_replay_diagnostic` | 2 | **0** |
`pwc_v5_teaching` | 3 | 0 |

So the rollout path already exists: **46 ordinary players are enrolled
in a personalised coach flag today.** Granting a flag is the pilot.

**And a correction to my own account of engagement.** Split by cohort,
the twenty-item diagnostic was not ignored by real players:

| Cohort | Sessions | Answers | Complete |
|---|---|---|---|
ordinary | **41** | **155** | **3** |
reviewer | 6 | 37 | 0 |
unknown | 3 | 3 | 0 |

Ordinary players attempted it 41 times and gave 155 answers. So
"nobody was ever offered an assessment" is **wrong for this surface** —
it was offered, attempted, and 3 of 41 sessions finished. What is true
is that the *graded* surfaces (board geometry, the home diagnostic)
reached almost nobody, and that no assessment evidence has ever reached
a profile.

**Telemetry gaps, named rather than counted as zero:**

- `product_events` covers **23 of 143** players, and **16 of the 68**
  eligible.
- `home_diagnostic_started` and `home_diagnostic_completed`: the events
  exist in the registry and **were never once recorded**, although
  `home_diagnostic_shown` has 14 rows. The emitters never fired.
- The board-geometry entry card has **no impression event at all**.
- `user_concept_understanding` holds 5,436 rows and **0** traceable to
  any assessment.

### 3b. `learning_sessions` / `board_geometry` — never offered

3 sessions, **1 account**, `user_8b599930d7ef`, which has
`is_reviewer: True`. `feature_enabled()` returns true for reviewers, so
the only person who saw it is the reviewer.

The surface itself is good: a versioned event model with
`answer_submitted` carrying stage, response, result, attempt number,
hint level, revealed, **`evidence_eligible`** and
**`rejection_reason`**, plus `hint_requested`, 24-hour
`delayed_recall`, and an `independent_passed` gate. That is most of the
"shared versioned event model" the brief asks to build — **it already
exists.**

`docker-compose.yml:253` sets `BOARD_GEOMETRY_LEARNING=true`, so the
flag is probably on in prod. **Not verified** — I cannot read the live
container's env from here. Whoever can should check it, because if it
is on, then the entry card on `/training/prescribed` has been visible
and unused, which is a discoverability finding rather than a gate.

### 3c. `learning_sessions` / `personalized_curriculum` — internal only

532 sessions but **2 accounts**: one `@chessguru.ai` internal address
and the reviewer. 508 of 532 sessions hold exactly one answer.

### Did the evidence reach the player's profile?

No. `user_concept_understanding` holds 5,436 rows and **0** reference
this lesson or its modules. Across *all* learning sessions, **3
accounts** have ever submitted a single answer, while **54** hold
shadow rows that were computed and never shown.

So for the 37 `AS`-bound rows the blocker is not telemetry and not
disinterest. It is that graded assessment has never been put in front
of a real cohort — and the one assessment that was, was too long.

---

## 4. What is left, in order of rows unblocked

1. **37 rows — offer a short assessment to real players.** Needs a
   product decision, not engineering: the engine, the event model and
   the grading all exist.
2. **16 rows — wire Q into the analysis worker and backfill.** The
   primitive is built and tested. The backfill needs a decision on depth
   and scope: criticals only at depth 16 is ~175 core-hours, the whole
   corpus at the same depth is ~839. Nothing has been run.
3. **14 rows — a calibrated human-difficulty model.** Needs Maia
   weights on the server (`/opt/chessguru/human_chess` was verified
   empty on 2026-11-27) and a calibration programme. Mohit's 2026-11-30
   ruling forbids the cheap route of deriving difficulty from the
   resulting error, which is correct and makes this expensive.
4. **3 rows — install Syzygy on the server.** Ops.
5. **2 rows — wait.** Nothing to build.

### Still open from the brief

- The 19 `unit_decision` rows need their eligible unit stated. The
  ambiguous predicate, a counterexample and a recommendation per row is
  not yet written.
- Nothing logs that an assessment was **offered**, which is why
  "never offered" had to be inferred from who holds shadow rows.
  CG-23-15 (training avoidance) and CG-23-16 (challenge avoidance)
  *are* that measurement, so they cannot be built until it exists.
- `concept_mastery` granting has been stalled since 2026-09-17
  (recorded 2026-09-19, not re-verified today), which affects
  CG-23-08 motif mastery.
