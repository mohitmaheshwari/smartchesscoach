# Execution order — begin implementing, not another planning round

**Start here after reading `00_SHARED_MEASUREMENT_CONTRACTS.md`.** The 182 per-ID answers are complete as proposed specifications; they are not completed or validated detector code. Use the row files and CSV to create/reconcile the backlog against the actual registry, and retain the canonical catalogue and current outcome ledger. The source brief expressly asks for category batches, so process each batch as a small vertical slice rather than attempting a single large merge.

## Decisions to take as the proposed implementation baseline

1. Keep the full 523 concepts in scope. Rename waived statuses to the actual blocker where useful, not deleted. Do not change the canonical wording or global outcome count in this task.
2. Use existing move/player/composite runners only. Where a sequence is needed, collect move evidence and aggregate chronological decisions in player scope. Do not create a game-scope runner just to fit these specifications.
3. Use real legal-move trees and target-specific mechanism proof. Engine evaluations nominate/qualify a choice but do not alone prove why a motif works. Uncertainty produces abstention, not denial.
4. Add targeted opponent engine analysis for OPP rows, or leave those outcomes blocked if unavailable. Never assume own-move data includes opponent evaluations.
5. Separate neutral preferences from avoidable faults, execution proxies from direct knowledge, and observation from attribution. Tap-first assessment is the approved approach; game moves alone cannot establish an internal calculation or self-assessment.
6. Build and validate shared primitives once, consume them across categories, and reuse existing functions where correct. Q/TACT/TH/ACT/PLAN/DIFF must use the same production and simulation definitions.
7. Exact chess proof, independent reviewed positional data, real-player calibration, and direct assessment data are distinct sources of truth. Puzzle theme tags do not establish all four tactical outcomes or any psychological trait. Preserve original recall requirement where applicable and disclose all precision/coverage limits.

## Initial parallel workstreams and completion gates

| Batch | Start condition / task | Concrete output | Acceptance / release constraint |
|---|---|---|---|
| 00 | Inspect actual code and map existing function signatures; confirm the 182 IDs and all dependencies; stop after recording actual availability. | Registry mappings, availability matrix; failing negative fixtures before any algorithm change. | No new detector count just for mapping. Do not repeat a general audit. |
| 01 | Shared Q/TACT/MATE and score convention. | Candidate identity + stable evaluation, bounded proof, legal alternatives, exact shortest-mate solver; test existing functions before replacing them. | White/Black score signs, draw rules, exact mate depth, valid equivalent moves, horizon abstention. |
| 02 | TH and defense/attention family. | Mechanism-specific threat proof, same-position alternatives, 05-02 and 08-41, then 07-09/10 and related defense rows. | Real prior threat vs newly-created threat, legal threat witnesses, sound counterattack and unavoidable threat controls. |
| 03 | Direct tactical and mate families. | Process category 08 and 09 move-level rows in small sets; separate recognition/execution/prevention/retention, do not publish untested outcomes. | Independent motif label benchmark, hand-reviewed negatives and proof completeness. |
| 04 | History, exposure, clocks, opponent evaluation. | H, OPEN, CLOCK and OPP providers, own/opponent score separation, legally coherent games and termination reason; category 10/20 reducers. | Missing prefix, transposition rights, clock correctness, opponent gifts, deduplication. |
| 05 | Human difficulty, risk and activity (research in parallel from day one). | DIFF baseline vs actual context, RISK, ACT and STRUCT role features, matched cohort AG. | No outcome leakage; real held-out calibration, equivalent moves, useful quiet defense, independent game sampling. |
| 06 | Assessments (parallel product delivery). | AS capture + 12 reusable interactions, first independent attempts, grading and mastery safeguards; category 07, 15, 24. | Direct task data, cue/hint/feedback controls, accepted alternatives, no hidden mind-reading. |
| 07 | Positional and attacking families. | Category 11/13 move evidence and sequence reductions; shared ACT/STRUCT/TH/PLAN. | Gold review of concrete mechanism and strategic alternatives, not positional eval agreement alone. |
| 08 | Planning and judgment. | Category 16/17 and 06; objective graph, practical-risk comparisons, progression and switching episodes. | No forced or valid unchanged plan as failure; ambiguous plans abstain; neutral preference not weakness. |
| 09 | Endgame and other 126. | Syzygy install/verify, remaining prerequisites, training and ratings/metadata, unproven code benchmarks. | Exact result domain, named mechanism tested separately; independent teaching/retention evidence. |
| 10 | Projection and coaching. | Ship only independently validated outcomes into appropriate caption/profile/plan/assessment surfaces; measure actual usefulness and real-game transfer. | Production parity, replay/backfill safe, evidence visible, no shadow or unsupported claim leakage. |

Workstreams 01–03, 04, 05, 06 and 09 can overlap wherever prerequisites permit. No need to wait until every research primitive is complete to implement exact chess detectors. The proposed grouping in `182_ROW_IMPLEMENTATION_MATRIX.csv` is not an assertion that any dependency exists or is approved for production.

## Recommended first vertical slice

- Q + MATE: CG-09-03 (mate in three). Exact legal shortest-depth proof and equivalent solution tests; isolate depth classification from missed-mate severity.
- TH: CG-05-02 (opponent-threat neglect), CG-08-41 (tactical defense) as shared witness with different semantic labels; no double-counted independent evidence.
- TACT: CG-08-14 (deflection), CG-08-15 (decoy), CG-08-16 (attraction). Same proof engine, specific duty vs destination vs offer distinctions.
- AS: CG-15-04 (calculation accuracy) and CG-24-02 (confidence calibration) via explicit tap/board submissions. Demonstrate capture, grading, denominators and insufficient-evidence handling end-to-end before expanding.
- DIFF: CG-20-19 (high-difficulty error) in shadow after pre-move predictor is independently calibrated; change chosen move with same position to demonstrate no leakage. This work must continue even if exact tactics are easier.

These are proposed start priorities, not a scope reduction or promise of passing benchmarks. The current runtime/registry and deployment safeguards prevail.

## Definition of done per row / per outcome

- [ ] Canonical FIRE and MUST NOT FIRE clauses linked, semantic predicate and input requirements implemented.
- [ ] Required provider availability measured; missing input states persisted distinctly.
- [ ] Positive / hard negative / boundary / valid alternative / White-Black controls and row-specific falsifier executed.
- [ ] Actual actor, healthy, weak, confounder, inversion, insufficient-data tests for applicable player behavior; verify generated evidence, exact counts and MDE.
- [ ] Applicable external reference/independent reviewer or exact oracle; record precision, recall, FPR, coverage, uncertainty, and no-holdout leakage. Synthetic-only is not independent validation.
- [ ] Actual runtime invocation and persistence verified, opportunity denominator and episode deduplication correct.
- [ ] Player-facing projection test and permitted quality grade; no unsupported inference or neutral style fault; shadow isolation maintained.
- [ ] Regression suite, versioned backfill/rollback and measurable coverage in existing ledger.

If a row cannot clear a stage, leave specific blocker and move to an independent row. Don't mark all four outcomes of a motif complete because a single geometric event was implemented. Never change predicate solely to increase fire rates. Do not deploy unreviewed changes just because this handoff exists.

## Implementation report after each category batch

```
Canonical ID / outcome:
Actual file/function reused or added:
Dependencies available / unavailable:
Semantic proof and exclusions:
Positive / negative controls (counts, pass, fail, abstain):
Independent reference/version, sample, precision/recall/FPR or correct metric:
Uncertainty, opportunity counts, coverage, MDE when applicable:
Runtime invocation / evidence storage / projection:
Status and remaining blocker:
Commit / tests / regression evidence:
```

Report actual coverage delta (not function count) by canonical outcome and chess/behavioral domain. No claim of real-world validation without independent evidence. A failed test does not authorize removal from the 523 list.

## Copy-ready start instruction to Claude

Read `00_SHARED_MEASUREMENT_CONTRACTS.md`, `01_GROUP_A_ALGORITHMS.md`, `02_GROUP_B_OPERATIONAL_DEFINITIONS.md`, and this document. The CSV is the machine-readable companion. The 126 outside-brief rows remain tracked in `04_OTHER_126_DEPENDENCIES.md`.

You asked for specific algorithms and operational definitions. They are supplied for every one of the 182 IDs. Preserve the original canonical specification and outcome ledger. Inspect the actual function signatures and dependencies, then implement in category batches. Reuse working code; do not rewrite functioning primitives. Treat the proposed decision procedures as falsifiable specifications, not proven implementations. Test them with the supplied negative controls and independent evidence. Where a provider is missing, build it once or keep the affected outcome blocked with precise reason. Do not fabricate a game-scope runner, opponent score, historical exposure, or psychological inference. Continue independent chess and behavioral work in parallel. Keep shadow outputs isolated. Escalate only a real semantic ambiguity, significant production risk, or evidence that a proposed definition fails its controls; include the smallest reproducible position/sequence and suggested alternative. Do not ask for routine approval after each row. Begin implementing the first vertical slice, report concrete commits and independently tested results, then proceed systematically. All 523 canonical concepts remain in scope.
