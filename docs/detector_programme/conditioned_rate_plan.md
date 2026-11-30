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

---

# Episode detectors — the 16-row unlock, built 2026-11-30

`backend/services/game_evaluation_episodes.py`, commits `5357126e` and
`6a51a83f`. 12 controls. Eleven of the sixteen now run; the other five
(CG-19-02 material, 19-03 positional, 19-04 initiative, 19-05 opening
transition, 19-13 renewed chance) need one more input each.

Measured on **3,708 games across 10 players**. Each rate has a real
opportunity denominator — the chance had to arise before a miss can count.

| detector | chances | fires | rate | per-player |
|---|---:|---:|---:|---|
| CG-19-01 Winning-position conversion | 2193 | 1556 | 71.0% | 67–76% |
| CG-19-06 Advantage leakage | 2193 | 309 | 14.1% | 5–22% |
| CG-19-07 Winning-to-losing collapse | 2193 | 248 | 11.3% | 1–17% |
| CG-19-08 Winning-to-drawn failure | 2193 | 99 | 4.5% | 0–7% |
| CG-19-09 Draw-to-loss failure | 3685 | 1408 | 38.2% | 2–45% |
| CG-19-10 Losing-to-drawn recovery | 1694 | 293 | 17.3% | 12–23% |
| CG-19-11 Losing-to-winning comeback | 1694 | 208 | 12.3% | 7–17% |
| CG-19-14 Game-closing efficiency | 1556 | 1330 | 85.5% | 77–98% |
| CG-19-16 Advantage volatility | 3706 | 40 | 1.1% | 0–2% |
| CG-03-12 Comeback ability | 1694 | 357 | 21.1% | 15–26% |
| CG-03-14 Premature resignation | 788 | 256 | 32.5% | 11–98% |

## Two results that did not survive a second look

**CG-19-06 first read 75.8%** — almost exactly the 71.0% that convert. Three
defects, all mine: the 300cp threshold sat near the 30th percentile of a
distribution I never plotted; the top deciles (10,090 and 18,693) are mate
scores being summed as centipawns; and it never checked the advantage
*eroded*, so a player bleeding 900cp while still winning fired. Rewritten to
the contract's own wording — a sequence of at least three concessions, no
single catastrophe, and the winning state must actually end. **75.8% →
14.1%.**

**CG-03-14 first read 61.3%**, i.e. three resignations in five were
premature. People do not do that. `termination: "resignation"` says the
*game* ended by resignation, **not that the user resigned**: on 1,401 such
games the final evaluations came out symmetric about zero (deciles −5351 …
+10 … +5394) because in half of them the opponent resigned and the user won.
Denominator narrowed to games the user lost by resignation: 1,622 → 788,
rate 61.3% → **32.5%**.

## Still not settled — three of the eleven carry a named caveat

- **CG-19-09**: the denominator is near-universal — 3,685 of 3,708 games
  hold an established balanced state, because games start equal. The chance
  needs narrowing to a genuine mid-game equilibrium.
- **CG-03-14**: the −500cp threshold is **not locked**. The premature share
  runs 16.4% at −100cp, 32.5% at −500cp, 76.5% at −1200cp. One player reads
  98% and needs explaining before this is quoted.
- **CG-19-14**: "last state winning and no reversal" is not the contract's
  "minimises avoidable risk through conversion". At 85.5% it is close to
  measuring "won a won game".

## Where the 125 stand now

| status | rows |
|---|---:|
| running (READY 17 + OBSERVATION 16 + EPISODE 11) | **44** |
| PRIMITIVE | 32 |
| SESSION | 31 |
| DATA | 12 |
| COMPOSITE | 6 |

Eleven of the 44 carry a named confound and must not reach a player as
findings until the control exists.

---

# The game-sequence engine — built 2026-11-30, commit `529416f8`

`backend/services/player_game_sequence.py`, 13 controls.

Nineteen rows condition on a game's **position** rather than its contents.
This computes the position once — session, index in session, session size,
requeue gap, win/loss streak before the game, rating change — and the
existing conditioned-rate engine then treats those as ordinary game-level
slices. No second statistical machine, no second baseline, no second
significance test.

## The session boundary is a convention, and the code says so

Measured on **15,491 inter-game gaps** across the 12 most active players,
the distribution is heavy-tailed with **no clean bimodality**. Density per
minute:

| gap | per minute |
|---|---:|
| 5–10 min | **867** (peak) |
| 10–15 | 321 |
| 15–20 | 165 |
| 20–30 | 55 |
| 30–45 | 29 |
| 45–60 | 23 |
| 60–90 | 17 |
| 120–180 | 8 |
| 360–720 | 2 |

Monotonic. There is no trough to put a boundary in. The knee — where the
fall stops being steep — is around 20–30 minutes, and 72.4% of all gaps are
under an hour.

So `SESSION_GAP_MINUTES` is a **declared choice, not a discovered fact**.
It is a function parameter rather than a constant, and the six detectors
that read it carry a confound stating their verdict must be shown at other
gap values before it is quoted.

Dates: `played_at_utc` parses on 800 of 800 sampled games. `date_played`
and `played_at_raw` manage 97.8%, `date_played_iso` only 54.2%. Undated
games are **dropped** — guessing a game's place would invent the very
structure these detectors measure.

## Four corrupted rows, and why

Rewriting the definitions table with a regex corrupted it. `blocker=`
strings spanning two source lines did not match the pattern, so each
replacement landed on the **next** row and cascaded: CG-03-14 → CG-04-01 →
CG-04-02 → CG-04-03, stopping at the COMPOSITE row. CG-04-01 was carrying
CG-03-14's resignation denominator while reporting itself as a running
detector.

The measured results reported earlier are unaffected — the episode runner
carries its own detector list and never reads this table.

Two invariants added so this cannot recur quietly: no two EPISODE rows may
state the same denominator, and no two detectors may share a confound.
Generic blockers still repeat by design — six rows share the `is_critical`
explanation.

## Where the 125 stand

| status | rows |
|---|---:|
| **running** (READY 22 + OBSERVATION 17 + EPISODE 11) | **50** |
| PRIMITIVE | 32 |
| SESSION | 25 |
| DATA | 12 |
| COMPOSITE | 6 |

17 of the 50 carry a named confound and must not reach a player as findings
until the control exists.

---

# Tilt, measured — and the sensitivity test that killed four of it

Six Tilt detectors, 8 most-analysed players, each slice against the **same
player's** matched baseline with a significance test.

| detector | 30 min | 60 min | 120 min |
|---|---|---|---|
| CG-04-01 Loss-streak deterioration | 0/8, +0.64pp | 0/8, +0.64pp | 0/8, +0.64pp |
| CG-04-02 Win-streak deterioration | 0/8, +0.61pp | 0/8, +0.61pp | 0/8, +0.61pp |
| CG-04-05 Session fatigue | 1/8, **+0.62** | 0/8, **−0.27** | 0/8, **−0.08** |
| CG-04-07 Marathon decline | 2/8, **+0.03** | 3/8, **+1.23** | 2/8, **+0.26** |
| CG-04-08 Break effectiveness | 1/8, **−0.37** | 0/8, **+0.09** | 0/8, **+0.38** |

## Two findings, and they point opposite ways

**Tilt as a shift in error rate barely exists.** Two or more consecutive
losses move the avoidable-error rate by about two-thirds of a percentage
point, and not distinguishably from chance for any of the eight players.
Same for a winning run, session fatigue and breaks. This is the same shape
as the +200-opponent result, where nine of fourteen players blunder *less*
against stronger opponents.

So a coaching line like *"you tilt after losses"* is **not supported by our
own data** and must not ship. If the behaviour is real it lives somewhere
other than the blunder rate — move choice, pace, risk, requeue speed — and
those are the primitives the blocked rows name.

**The four session-based detectors are unstable under their own
convention.** CG-04-05 and CG-04-08 *flip sign* between a 30-minute and a
60-minute session gap. CG-04-07 — the only one that fires — swings
forty-fold, from +0.03pp to +1.23pp, and fires for 2, then 3, then 2
players depending on a number nobody measured. Their `confound` fields now
read MEASURED UNSTABLE, which is stronger than the earlier "must be shown
at other values": it was shown, and it did not survive.

**CG-04-01 and CG-04-02 have no session dependency and are identical to the
second decimal across all three passes.** That is the control for this whole
exercise: the pipeline is deterministic, so the instability above comes from
the convention and not from noise.

## Next unlock, groundwork done

`human_model.clocks_s` is per-ply **remaining** seconds, alternating sides,
length equal to `clock_ply_count` — even indices White, odd Black. Present
on **51.5%** of 1,500 sampled games. That unlocks CG-03-01, 18-07, 18-08,
18-09 and 18-17.

One correction: I nearly concluded the increment was parsable too, because
the three games I first opened stored `time_control` as `"900+10"`. On 1,500
sampled games, `time_control` is the **category** ("blitz") on 98.0% and the
raw control on 2.0%, with an increment on 0.9%. CG-18-10 stays genuinely
blocked.

---

# Power: how to tell a wrong detector from insufficient data

Mohit, 2026-11-30: *"how do you know that the detector is wrong, maybe we
don't have sufficient data"*. He was right that I did not know. Every
verdict now carries `mde_pp`, the minimum detectable effect at 80% power,
and the eight best-analysed players re-run below with the baseline bug
fixed.

| detector | fired | med delta | med MDE | underpowered for |
|---|---:|---:|---:|---:|
| CG-01-09 Winning-position complacency | 8/8 | +9.36pp | 1.99 | 0 of 8 |
| CG-03-02 Positional-pressure collapse | 8/8 | +12.75pp | 3.09 | 0 of 8 |
| CG-03-04 Post-blunder collapse | 8/8 | +6.23pp | 2.13 | 0 of 8 |
| CG-02-03 Capture temptation | 6/8 | +3.47pp | 2.95 | 3 of 8 |
| CG-02-01 Impulsive move | 0/8 | **−8.47pp** | 2.35 | 0 of 8 |
| CG-02-07 Premature sacrifice | 0/8 | **−17.74pp** | 3.36 | 0 of 8 |
| CG-03-08 Defensive resilience | 0/8 | −7.55pp | 3.12 | 2 of 8 |
| CG-04-01 Loss-streak deterioration | 0/8 | +0.60pp | 2.03 | **4 of 8** |
| CG-04-02 Win-streak deterioration | 1/8 | −0.63pp | 1.97 | **4 of 8** |
| CG-01-03 Rating intimidation | 1/8 | −0.01pp | **9.40** | **3 of 8, 5 no sample** |
| CG-01-05 Strong-opponent focus | 1/8 | +3.98pp | **11.60** | **2 of 8, 5 no sample** |
| CG-01-01 Overconfidence | 0/8 | +0.68pp | **4.94** | **1 of 8, 7 no sample** |
| CG-02-04 Check temptation | 1/8 | +1.36pp | **6.60** | **7 of 8** |
| CG-04-05 Session fatigue | 0/8 | −0.27pp | 2.66 | **7 of 8** |
| CG-04-08 Break effectiveness | 0/8 | +0.09pp | **3.94** | **7 of 8** |

## Three different answers, which the old report conflated

**1. Genuinely insufficient data — Mohit's hypothesis, confirmed.**
CG-01-01, CG-01-03, CG-01-05, CG-02-04, CG-04-05, CG-04-08. The
opponent-strength rows are the clearest: five of eight players do not have
enough games against opponents 200+ points stronger to compare at all, and
for those who do the MDE is 9–12pp. **No conclusion of any kind should be
drawn from these**, in either direction. More games against much stronger
opposition is the only fix, and we cannot manufacture it.

**2. Adequately powered, and the answer is no — for some players only.**
CG-04-01 is now null at +0.60pp against an MDE of 2.03pp, but the test is
adequate for only **four of the eight** players. So: for those four, no
loss-streak effect above about two percentage points. For the other four,
unknown. That is the whole honest claim, and it is much narrower than "tilt
barely exists".

**3. Well powered, and the effect runs the OTHER way.**
CG-02-01 says moves played unusually fast carry an error rate **8.47pp
LOWER** than normal-pace moves, and CG-02-07 says sacrifices run 17.74pp
lower — both far outside their noise floors. These are not nulls, they are
findings, and they are findings about my slice rather than the player: a
move is fast *because it is obvious* (recaptures, forced replies), and
`is_sacrifice` evidently flags sound sacrifices. Both slices condition on
something that correlates with position difficulty, which is the same
missing primitive that blocked CG-03-03 and CG-21-14.

## The design bug the power calculation found

Baseline slice `no_streak` required `wins_before == 0` **and**
`losses_before == 0`. After any decisive game a streak of at least one
exists, so it selected almost only games following a **draw**: 406
decisions against 3,060 in the slice it was meant to control, MDE 5.22pp.
Repointed to `not_after_loss`: 6,455 decisions, MDE 2.03pp. A suspiciously
small denominator is a symptom, not just a limitation.

## A retracted fire, not only a retracted null

CG-01-03 was listed as "clean and defensible". It fired at +7.14pp with
p=0.048 on a slice of **89 decisions** against an MDE of 9.40pp — inside
its own noise floor, which is what a false positive looks like. Power must
be checked on positives too.

## What a Claude classifier can and cannot settle here

It cannot fix power. Power comes from sample size; asking a model about 406
decisions does not create more of them.

It settles a different and equally real failure: **whether the metric
measures the concept.** My instrument is a cp_loss-based error rate. If
tilt shows up instead as reckless move choice, premature attacks or playing
on in dead positions, no amount of my own arithmetic will reveal it.

The design that works for a behavioural row, blind and gradeable:

- take **pairs** of games from the same player, one inside a losing run and
  one not, matched on time control and opponent strength;
- strip every label — no result, no ratings, no dates, no cp_loss;
- ask the model which game shows worse decision-making, and why;
- **grade the model first** on pairs whose cp_loss difference is large, so
  its error rate on this task is known before it judges the close ones.

If the model cannot tell either, that is independent corroboration of the
null. If it can tell where my metric cannot, my metric is the wrong
instrument — which is the one finding I can never produce alone.
