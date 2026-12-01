# Behaviour acting spec — scope

**Status: AWAITING MOHIT SIGNOFF.** Live page for review:
https://claude.ai/artifact/9kKGq3yTeu7ujdRbdtJ3xf

---

## 0. Existing surfaces audit

**What already exists for this need.** `backend/scripts/simulate_and_review.py`
(475 lines, written 2026-11-30). Maia picks the moves, Stockfish grades
them, five hand-picked `SimPlayer` profiles inject faults, and the result
is run through `detector_bus`. It already covers: game generation, engine
grading, the bus call, and per-profile reporting.

**What it already provides, at render-output level.** A `SimPlayer` with
`blunder_when` drawn from five contexts (`winning` / `losing` /
`critical` / `balanced` / `always`), one `blunder_rate`, one `rush_when`,
and a fast/slow second pair. It produced 4,292 decisions across five
profiles on 2026-11-30.

**Overlap and genuine differentiation.** The overlap is total on
machinery and near-zero on coverage. Measured 2026-12-01, of the 39
registered behavioural rows: 22 need move-time variation this cannot
express, 15 need a move-choice bias, 11 need colour or format, 7 need an
opponent rating gap, 6 need session structure, 6 need phase or position
type, 5 need post-event state. The existing profiles can perform roughly
six of the 154 behavioural rows.

**Decision: EXTEND.** `simulate_and_review.py` keeps the engine, the
grading and the bus call. `SimPlayer` gains the twelve dials, and the
five ad-hoc profiles are replaced by a cast generated from the spec. No
new harness, no second simulator.

---

## 1. What it is

Every behavioural detector already states the behaviour it fires on, in
its own FIRE clause. So each one gets an actor who does exactly that,
pushed to a caricature — typically a 90% rate against a 2% baseline —
and a control who is identical except for that one thing. The detector
must fire on the actor and stay silent on the control.

The point of the caricature is to remove the statistical excuse. On
2026-11-30 I reported that 37 of 39 behavioural detectors "had no
power". That was wrong: I control the simulator, so I can make the
effect as large and the sample as big as the detector needs. **A
detector that cannot see its own caricature is broken, not
underpowered.**

## 2. What the user sees

No end-user surface. The reader is Mohit, and the output is a pass/fail
table per detector:

```
CG-01-09  Winning-position complacency
  actor    complacent_when_winning   fired   +88.1pp   p < 1e-12   PASS
  control  flat_control              fired   + 9.0pp   p = 3.5e-4  FAIL
  verdict  FIRES ON BOTH — distinguishes nothing
```

That third line is the one that matters. It is what CG-01-09 actually
did on 2026-11-30, and the reason the control is not optional.

## 3. In scope (V1)

- Twelve dials on `SimPlayer`: score, criticality, opponent strength,
  clock, move-choice bias, what-just-happened, session shape, timing
  between games, colour/format/phase, termination, position type, game
  metadata.
- 71 actors, each pushing one dial, plus `flat_control`.
- A scene for all 154 behavioural rows across 10 categories: an actor, a
  control, a test shape, or a named reason why not.
- Four test shapes, because not every row is a fault: `fault` (100),
  `slice` (30), `preference` (16), `must_not_fire` (8).
- The 50 registered behavioural rows run today.
- Generated, not typed: `scripts/build_behaviour_sim_spec.py` emits
  `data/behaviour_sim_spec.json`, and refuses to emit if any row has no
  actor, no block and no exclusion.

## 4. Explicitly out of scope (V1)

- **Calibration against real players.** Firing on a 90% caricature shows
  the detector *can* see the behaviour. It does not show it sees a real
  15% human, and it says nothing about false positives on real play.
  Necessary condition only.
- **Self-awareness and metacognition (13 rows).** Needs the player to
  report his own assessment, candidates or line. No simulated game can
  supply it; blocked on the tap-first thinking surface.
- **Rating and development (13 rows).** Needs a rating history over
  months. Blocked on writing a synthetic rating series.
- **Advantage conversion and survival (16 rows).** Position-scope, not
  behavioural; the move-scope harness covers them.
- **CG-02-13 plan abandonment** — blocked on the objective-graph
  definition. **CG-03-09 must-win** — needs an event rule or a stated
  goal. **CG-04-10 rating-loss recovery** — needs the rating series.
  **CG-06-14 draw acceptance** — needs draw offers.
- Writing simulated games to any real database. Generated in memory,
  written nowhere.

## 5. Success criteria

1. All 50 registered behavioural rows produce a verdict on both actor and
   control — no row reports a null.
2. Every row that fires on its control is reported as distinguishing
   nothing, by name. **This number is the finding**, not a failure to
   hide: CG-01-09 is already known to be one.
3. Each of the 8 `must_not_fire` rows stays silent on its actor.
4. Each of the 30 `slice` rows comes back populated, and paired slices
   built to differ do differ.

## 6. Open questions

- **Is the caricature rate right at 90% vs 2%?**
  Why unresolved: it is a choice about how hard the test should be, and a
  detector that needs a 90% caricature to fire is itself a finding worth
  reporting separately.
  Unblocking step: run at 90%, then re-run the passers at 30% and 15% to
  find each detector's own detection floor. That floor is the useful
  number, and it is measured rather than chosen.
- **Does a `preference` row need a negative control at all?**
  Why unresolved: nothing in CG-06 is an error, so "stayed silent" is not
  meaningful. The mirror actor is used instead.
  Unblocking step: Mohit's read on whether mirror-separation is the right
  bar for a preference.

## 7. Pre-code requirements

- `data/behaviour_sim_spec.json` generated and every row accounted for —
  **DONE**, the generator refuses to emit otherwise.
- Maia and Stockfish reachable locally — **DONE**, both used on
  2026-11-30.
- Mohit's signoff on the bar and the twelve dials — **PENDING**. This is
  the gate; no code on `SimPlayer` until then.

---

*Generated spec: `backend/data/behaviour_sim_spec.json`
(by `backend/scripts/build_behaviour_sim_spec.py`).*
