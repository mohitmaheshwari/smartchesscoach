# The conditioned-rate half of the catalogue — 125 detectors, one engine

Written 2026-11-30, after Mohit's instruction: *"try to define each one with
your own claude classifier in one sentence ... so plan is first define each
detector and then develop algorithm for that."*

## Why 523 looked impossible, and why it is not

Until today I was pricing every catalogue row at the cost of the skewer:
candidate filter, payoff proof, attribution, abstention, controls, tests —
roughly a day each. 523 days is not a plan.

They are not all that animal. Reading the contracts of categories 01, 02,
03, 04, 18, 19, 21 and 22 together, **125 of them are one algorithm asked
125 questions**:

> take a SLICE of this player's own decisions, measure a RATE we already
> store, compare it against a matched BASELINE of the same player, and
> require REPETITION before saying anything.

CG-01-03 is *(opponent 200+ stronger)* × *(avoidable-error rate)* vs *(his
even games)*. CG-01-09 is *(after a winning advantage)* × *(error rate)* vs
*(his balanced positions)*. CG-18-04 is *(critical decision)* × *(rush
rate)* vs *(ordinary decisions)*. Same engine, three configuration rows.

## The definition step is the cheap test, not paperwork

CG-01-02's shorthand — *"underconfidence = blunders more against +200
opponents"* — was defined, built and measured on 14 players inside an hour
on 2026-11-30.

**It is false on our corpus.** Nine of the fourteen blunder *less* against
stronger opponents, and most think *longer*. The largest effect runs the
wrong way: 3.48% against stronger versus 8.93% in even games.

The catalogue's own FIRE clause had already said the sharper thing —
*"forgoes sound active options in favor of inferior defensive choices"* —
which needs a move-activity classifier we do not have. The one-sentence
definition is what surfaced that, before anyone built the wrong detector.

## Where the 125 stand

| status | rows | meaning |
|---|---:|---|
| READY | 17 | runs on the engine today; fires or stays silent |
| OBSERVATION | 16 | the contract asks for a reported summary, not a diagnosis |
| PRIMITIVE | 32 | needs one chess classification we do not store |
| SESSION | 42 | same shape, but the unit is a game or a sitting, not a move |
| DATA | 12 | needs data we do not capture |
| COMPOSITE | 6 | waits on its inputs |

Eight of the READY rows additionally carry a `confound`: the engine runs
them, but their own MUST NOT FIRE clause names a rival explanation that is
not yet excluded. Those fires are measurements, not findings, and must not
reach a player until the control exists.

## First run, 10 players, 2026-11-30

23 READY detectors ran before the correction below; **11 fired for at least
one player.** The clean ones:

| detector | fired for | effect |
|---|---:|---|
| CG-01-03 Rating intimidation | 1 of 10 | 23.60% vs 16.46%, p=0.048 |
| CG-01-05 Strong-opponent focus | 2 of 10 | +7.3 to +11.8pp best-move rate |
| CG-02-11 Unnecessary forcing moves | 7 of 10 | +2.4 to +6.2pp |
| CG-02-03 Capture temptation | 7 of 10 | +2.5 to +4.7pp (confounded) |

These four condition on something the player does not choose in response to
the position's difficulty — the opponent's rating, or whether his move was
forcing when the best move was not. That is what makes them defensible.

## The correction this run forced: `is_critical` is the error label

CG-03-10 fired for 10 of 10 players at **+57.87pp** — a 6.36% best-move
rate at "critical" decisions against 64.22% at ordinary ones. That is not a
finding, it is a definition reading itself back.

`analysis_interpreter.py:440`:

```python
# TRIGGER 1: Tactical Severity (cp_loss >= 100)
if cp_loss >= 100 or evaluation in ["blunder", "mistake"]:
    is_critical = True
```

Measured in stored data on 2,168 sampled decisions, 2026-11-30: **100% of
≥100cp errors are marked critical**, and 90.6% of critical moves are ≥100cp
errors. `is_critical` is the outcome, not a property of the position before
the move.

Mohit's ruling 5 of 2026-11-30 forbids exactly this: *"Do not use the
resulting move error to define the pre-move difficulty."* So six detectors
that sliced on it — CG-01-12, CG-02-02, CG-03-10, CG-18-02, CG-18-03,
CG-18-04 — moved from READY to PRIMITIVE, blocked on a pre-move criticality
measure that does not yet exist.

This is the second time in one day a definition step killed a detector
before it shipped, and both times the catalogue's own wording had already
warned about it.

Definitions and configuration live in the same records, in
[backend/data/conditioned_rate_definitions.py](../../backend/data/conditioned_rate_definitions.py),
so a stated definition cannot drift from what the code does. The engine is
[backend/services/behaviour_conditioned_rate.py](../../backend/services/behaviour_conditioned_rate.py).

## The blockers cluster, which is what makes the rest affordable

Grouping the 84 non-runnable rows by their *named* blocker:

**SESSION (42) collapses to four pieces of work.**

| build this | unlocks |
|---|---:|
| per-game evaluation episodes (established winning / balanced / losing, and the transitions) | **16** |
| games ordered in time → sessions, streaks, inter-game intervals | **11** |
| the rating series over dated games | 6 |
| a peer benchmark across the 55 users with 40+ analysed games | 2 |

**DATA (12) is mostly not missing data.** Five rows (CG-03-01, 18-07, 18-08,
18-09, 18-17) are blocked on *clock remaining* — and `human_model.clocks_s`
is present on 282 of 600 sampled games (47%). The loader simply does not
read it. Genuinely absent: the opponent's clock (2), event standings (2),
rated/casual metadata (1), parsed increment (1), local timezone (1).

**PRIMITIVE (26) is fragmented, but five rows are nearly free** — material
balance (2), queens on board (1), castling sides (1), recapture (1) are all
one read of `fen_before`. The real chess work is `move_activity_class` (3
rows: CG-01-02, 01-06, 03-13) and `pawn_structure_class` (3 rows: CG-21-09
to 21-11). The rest are one apiece.

So the ordering that buys the most per unit of work:

1. game-episode extractor → 16 rows
2. time-ordered game sequence → 11 rows
3. read `human_model.clocks_s` → 5 rows
4. the cheap FEN primitives → 5 rows
5. `move_activity_class` → 3 rows (real chess work)
6. `pawn_structure_class` → 3 rows (real chess work)

That is **82 of 125** with bounded, named work, on top of the 39 running
now.

## What the engine refuses to do

Nearly every MUST NOT FIRE clause in these categories says some version of
*"a difference alone is not a finding"*. So:

- The baseline is always the **same player**, never a population average.
  CG-01-02 forbids crediting *"a stronger opponent simply creating harder
  decisions"*; only his own matched decisions control for that.
- Every verdict carries a significance test against the slice labels being
  arbitrary. A bare rate difference is what the contracts call *"a single
  result is not a behavioral finding"*.
- Minimum sample on both sides, declared per detector, checked first.
- Time control is held fixed inside a comparison unless a detector names it
  as the slice. A 393.9s median move inside a slice of blitz games is a
  correspondence game leaking in, observed 2026-11-30.
- **Nothing here proves a mental state.** CG-01-01 says it outright: *"Do
  not infer a mental state from rating gap alone."* A fired detector is a
  measured behavioural regularity; its name is a label for that regularity.

## Controls on the engine itself

`backend/tests/test_behaviour_conditioned_rate.py`, 11 tests, all passing:

- a planted 30%-vs-5% difference **must** fire;
- identical rates **must not**;
- a difference in the wrong direction **must not**;
- a small sample refuses instead of guessing;
- twelve players whose slices are drawn from the *same* process fire at most
  twice — the false-positive rate is held near alpha;
- a decision is never its own control (overlapping slices are subtracted);
- the closed-form p-value agrees with the shuffling it replaced.

That last one earned its place. The first implementation was a pooled
two-proportion z-test and it disagreed with the permutation test by 0.043 on
a tied case; the fix was the hypergeometric normal approximation with a
continuity correction, which is what shuffling fixed-size groups actually
computes.
