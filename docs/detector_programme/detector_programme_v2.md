# Detector programme v2 — Phase 0 findings

**Canonical source of truth:** `backend/data/detector_catalogue_v1.csv`
(523 detectors, 25 categories). Verified on receipt: no duplicate ids, no
malformed ids, no numbering gaps, every row carries both a FIRE and a
MUST-NOT-FIRE clause, and the per-category counts match the semantic
specification's contents page exactly. The earlier figure of 470, taken from
the original pasted catalogue, is superseded.

**Status: Phase 0 audit. No mass implementation has begun.**

---

## 1. Coverage, counted the way the brief requires

Counting canonical rows that have *any* implementation inflates the number.
Category 08 and 09 rows each carry four outcomes — recognition, execution,
prevention, retention — so 523 detectors are **748 outcomes**.

| | count | of 748 |
|---|---|---|
| outcomes with an implementation | **30** | 4.0% |
| outcomes reaching a player | **17** | 2.3% |
| outcomes implemented but silent | 13 | 1.7% |

Implementation, validation and projection are tracked separately in
`detector_outcome_coverage.csv`; the 2.3% is the only figure that satisfies
both halves of the non-negotiable at once.

## 2. The finding that changes the shape of the work

**The gap is not that detectors do not exist. It is that they exist, are not
registered, and have never been validated.**

| | count |
|---|---|
| `detect_*` / `prove_*` / `verify_*` functions in the codebase | **237** |
| of those, referenced outside their own module | 100 |
| ids in the quality registry | 75 |
| ids permitted to influence a caption or plan | **30** |

So roughly three detector functions exist for every one that has an id, and
eight exist for every one allowed to speak.

**A worked example of why "registered" is not "fires".**
`services/chess_brain/detector_registry.py` registers three behavioural
detectors that map straight onto canonical rows:

| registered | canonical |
|---|---|
| `tilt_detector` | CG-04-04 Possible tilt episode |
| `impulse_move_detector` | CG-02-01 Impulsive move |
| `time_trouble_detector` | CG-18-08 Self-created time trouble |

All three have produced **zero stored output, ever** — nothing runs that
registry; the live runner is `services/concept_detectors/_runner.py`, a
different system. They are code, not measurements.

A caution on how this was found: the first call-graph scan reported 136
functions as "never called" and was **wrong** — it required a literal
`name(` and so missed every function dispatched through a tuple, dict or
registry, including ones this programme itself calls. The corrected scan
counts any reference. Any future audit of this kind needs the same sanity
check: name three functions known to be live and confirm the scan sees them.

## 3. The 59 "rejected" behavioural detectors, reclassified individually

The blanket exclusion is withdrawn. `docs/behavioural_measurement_data_inventory.md`
records **fourteen failed candidate measurements**, not fifty-nine tested
detectors, and a failed measurement is not an invalid concept. Each is now
classified against its canonical contract:

| measurement | result | canonical row | classification |
|---|---|---|---|
| tilt (one blunder causes the next) | 0.18 | CG-04-04 | **incorrect measurement framework** — measured as a permanent trait; the canonical row defines an *episode* needing multiple clustered signals |
| aggression | 0.23, then 0.06 | CG-06-01 | **semantic definition needs refinement** — measured as forcing-move frequency; CG-06-01 requires a preference *among multiple sound choices*, never measured |
| too-passive | spread 0.009 | CG-06-02, CG-16-07 | **incorrect measurement framework** — measured general defensive play; the canonical rows require *missed sound active opportunities* |
| comeback | flat | CG-03-12 | **semantic definition needs refinement** — measured as an outcome; CG-03-12 requires the player to *create or exploit* the recovery |
| session fatigue | bounces | CG-04-05 | **incorrect measurement framework** — needs matched decisions plus break recovery |
| punches up | 7 players | CG-01-03, CG-21-07 | **insufficient data** |
| errs-when-forcing | 0.28 | CG-02-11 | requires further validation |
| repeats-next-game | 0.68 | CG-04-09, CG-20-15 | requires further validation |
| notices-threats | 0.65 | CG-05-02 | requires further validation |
| endgame-weighted | 0.64 | category 14 | duplicate concept |
| opportunism | 0.50 | CG-19-12 | requires further validation |

**Every one of these stays in the programme.** The negative control that
matters is preserved: after-a-loss failure rate correlates 0.60 across halves
and climbs — and a control on games *not* following a loss climbs identically.
That correlation is playing strength, not tilt, and any rebuild of CG-04-04
must clear the same control.

## 4. What exists that nobody had mapped

Four frameworks already run and are not reflected in the registry:

- **Four-ability motif tracking.** `player_profiles.motif_recognition`
  (available vs found, 994 games) and `motif_anticipation` (faced vs allowed,
  654 games) over fork, pin, skewer, discovered, loose. These are
  *recognition* and *prevention* outcomes with denominators, for 5 motifs.
- **The behavioural trait method**, 8 traits live on `/home`.
- **Conditioning inputs** — `opponent_rating`, `time_control_category`,
  `opponent_strength_label` — built, used by no detector.
- **Two validity gates**, both built, both never run:
  the blind-label packet (built 2026-09-29 and 2026-10-18, never scored) and
  the concept review sheet (2026-11-28).

## 5. Artifacts

Living files in this directory, regenerated by `generate.py`:

| file | rows | what it holds |
|---|---|---|
| `detector_reconciliation.csv` | 75 | every registry id, many-to-many onto canonical ids, with class, alignment, code refs, outcomes, known false positives, disposition |
| `detector_outcome_coverage.csv` | 748 | one row per canonical outcome; implementation, validation and projection tracked apart |
| `detector_projection_matrix.csv` | 523 | intended product destination for every canonical detector |
| `detector_validation_registry.csv` | 75 | recall, precision, negative control, independent positives |
| `detector_dependency_matrix.csv` | 12 | what each detector rests on, including blocked external dependencies |
| `mapping_source.py` | 34 | the authored judgement, kept apart from measured evidence |

`generate.py` joins the authored judgement to measured evidence. A number in a
CSV is either measured or authored, never a blend.

## 5b. The largest single defect Phase 0 found: an unwired recorder

All **48 concept detectors** are driven by
`coach_memory.record_concept_applications_from_game`. That function is called
by `scripts/backfill_concept_detectors.py` and by the tests, and by **no
production code path** — its only mention in `routes/coach_play.py` is inside
a comment. The consequences are measured, not inferred:

- `coach_memory`: **0** of 140 documents carry `skill_grades`
- `user_concept_understanding`: **0** documents under any of these ids
- **11 of them sit at CAPTION grade** — the quality gate would let them speak,
  and they have never had anything to say

These are not unmeasured detectors. They are detectors whose recorder is
unwired, and they cover 24 canonical rows across openings, middlegame,
pawn structure and endgames. Fixing it is a wiring change, not a measurement
programme, and it is the cheapest coverage available anywhere in the
catalogue.

The same shape appears in `chess_brain/detector_registry.py` (tilt, impulse,
time trouble: registered, never dispatched, zero stored output). Two
independent registries, both complete, both disconnected.

## 6. Open decisions — these need Mohit, not more analysis

1. **All 75 registry ids are now classified; none remain unresolved.**
   39 partial_canonical, 10 duplicate, 7 projection_infrastructure,
   6 supporting_primitive, 6 validation_infrastructure,
   5 shared_multi_detector, 1 complete_canonical,
   1 semantically_incorrect (`gap:missed_tactic:missed_pin`, which reports
   pins already standing rather than moves that create one).
2. **Three canonical rows have two implementations each** — CG-08-01
   (`fork_opportunity` + `missed_fork`), CG-08-09 (`skewer_opportunity` +
   `missed_skewer`), CG-20-01 (`destination_safety_exact` + `simple_hang`).
   One owner must be declared per row.
3. **Blocked by external dependency:** CG-14-47 needs Syzygy, which is not
   installed. Category 24 (13 rows) and CG-23-09 retention need player
   interaction capture, which is not built. These are scheduled, not removed.
4. **Delivery.** 21,363 notifications, 0 ever read; the read instrumentation
   exists (`routes/notifications.py:99`, `Layout.jsx:184`), so the zero is
   real behaviour, not a missing field. It bounds the value of every detector
   above it.

## 7. What Phase 0 does not claim

No precision figure here is coach-reviewed. The skewer rule in v5 matches
CG-08-09's "rear non-pawn piece" convention, reached independently — that is
agreement on **one exclusion**, not a validated detector. CG-08-09's other
exclusions (protected rear target, refuted mechanism, unrelated engine gain)
are **not yet implemented**, and the 58% overclaim figure is one measurement
on 8,000 positions, reproducible but not independently replicated.
