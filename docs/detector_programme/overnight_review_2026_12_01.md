# The detector programme, overnight 2026-11-30 into 2026-12-01

Mohit asked for all 523 detectors built to a professional standard, then
reviewed by playing simulated users through them.

**523 is not done. 147 are, with their evidence attached.** The rest of
this document says what was built, what the review found, and what I
would not claim.

---

## 1. Coverage

| | count |
|---|---:|
| registered on the bus and running | **147** |
| — move-scope | 108 |
| — player-scope | 39 |
| waived, each with a named reason | 376 |
| **total, enforced by a test** | **523** |

That number is **computed, not asserted**. A test reads the catalogue and
the registry and fails if any row is neither registered nor waived, if
any row is both, or if a registration names a row that does not exist.
Nobody can write a coverage figure in a report and be wrong by 21 again,
which is what happened to "351 with no algorithm" yesterday.

Nothing is deployed. Twenty-seven commits on `working-code`.

---

## 2. The architecture, and why it is this shape

Every detector failure this repository has had came from the code and
the catalogue disagreeing with nothing noticing: `detect_queen_fork`
written and uncalled for ten weeks, `detect_opening_from_moves` living
in three files, two detectors rebuilt yesterday by someone who did not
know they existed. None was a chess problem.

- **One registry, one call site.** `derive_observations_for_game` calls
  the bus once per move. Adding a detector is a registration.
- **Declared needs, shared once.** One `detect_all_shapes` call serves
  fifteen rows; one multi-PV search serves every style row.
- **The nightly pipeline pays nothing for an engine.** The production
  context has no engine handle, so engine-tier detectors skip with a
  reason. Multi-PV is ~320 ms a move and would have turned analysis from
  seconds into minutes per game. A test asserts this.
- **Three outcomes, never collapsed**: fired, skipped-with-a-reason,
  errored. An abstention that reads as "no finding" makes every player
  look flawless.
- **Grades are bought with evidence.** Caption needs recall >= 0.95 on
  n >= 200 against labels we did not write **and** a negative control.
  Of eleven measurements, exactly two earned it: mate in one and mate in
  two. `back_rank_mate` at 100% recall stays shadow because its
  false-positive rate has never been measured.

Most of the coverage gain was **finding code that already existed**: 48
concept detectors behind a registry, including a complete endgame
curriculum, all sitting behind rows marked "no algorithm at all".

---

## 3. The review: five players whose faults I chose

Maia picks the moves so the games are human-like; Stockfish grades them
so `cp_loss`, `eval_before` and `best_move_uci` are real numbers. Ten
scenario starts, 60 games per player, **4,292 decisions**. Nothing
touches production.

### 3.1 The designed fault WAS detected

`complacent_when_winning` blunders 45% of the time when winning and
almost never otherwise. **CG-01-09 Winning-position complacency fires at
+11.2pp, p=2.67e-05.** That is the behavioural engine doing exactly its
job, on a fault nobody labelled for it.

### 3.2 And it fires on a player who does not have that fault

`steady_1200` blunders at a flat 10% in every context. **CG-01-09 fires
for him too, at +9.0pp, p=0.000347.**

This is not noise, and the cause is instructive. The simulator injects a
blunder by playing the worst of the engine's top four. In a winning
position the gap between best and fourth-best is wider, so a
uniform-probability error produces a LARGER centipawn loss when winning,
and the detector counts errors by a centipawn threshold. A player with
no complacency therefore shows a higher blunder RATE when winning.

That is precisely the confound CG-01-09's own contract names: *"winning
positions are harder to convert, so a higher error rate there may be
difficulty, not complacency."* The review has reproduced it
experimentally rather than quoting it, and it is the strongest argument
yet for finishing the difficulty primitive, which exists to control for
exactly this.

### 3.3 Two designed faults were not detected at all

`rushes_the_critical` (838 moves) and `collapses_when_losing` (638
moves) set off **nothing**. For both, CG-01-09 had the power to see an
effect of 8.7pp and 9.0pp and correctly stayed silent, so the engine is
not simply firing everywhere.

But **37 of 39 behavioural detectors had no power at all** at roughly
800 moves per player. They did not report "no effect"; they reported a
null too weak to mean anything. The two faults these players were built
around have no detector that can currently see them.

### 3.4 Move-scope detectors cannot tell players apart

The first version of the review ran only move-scope detectors, and the
same five rows topped all five profiles in nearly the same order. That
is correct behaviour, not a bug: a move-scope detector describes a
POSITION. Discrimination between players is a rate against the same
player's own baseline, and that is player-scope work.

### 3.5 Three rows fire on a fifth to two fifths of all decisions

`CG-12-01` isolated pawn 38.2%, `CG-13-19` king evacuation 25.0%,
`CG-12-05` passed pawn 22.8%. A detector that fires on a quarter of
every decision has not distinguished anything, whatever its verdict
says. These need a materiality gate before they go near a surface.

---

## 4. What the review caught, all of it mine

Every one of these passed the layer below it and was caught by the layer
above.

| | |
|---|---|
| 4 chess_brain adapters | registered, counted in coverage, **incapable of ever firing** — wrong signature, `TypeError` swallowed as "not applicable" |
| the same four, once fixed | fired on **every** move, because a `DetectorResult` object is always truthy and the adapter tested whether a result existed rather than what it said |
| `concept_rook_open_file` | registered against CG-11-09 (Semi-open-file control) instead of CG-11-08. Every conformance test passed: the id was real. The registered **name** is now checked against the catalogue's |
| 39 player-scope adapters | could never evaluate anything — the Row-to-Definition conversion did not exist, and the adapter reported the ImportError as "engine unavailable" |
| every player verdict | carried `None` where its numbers belong — the adapter asked `Verdict` for fields it does not have |
| the review itself | ran only move-scope detectors, so it could not answer its own question |
| measured nulls | were discarded, so "he does not do this" and "the sample could not show it" arrived identical — the withdrawn tilt claim's exact mistake |

---

## 5. The full test suite

9,521 tests: **285 failed, 128 errors** at HEAD, against **279 failed,
127 errors** at `b9374b3d` before any of tonight's work. Both runs were
full runs, not samples.

Diffing the failing-test sets gave 7 that were new, and every one of
them has an explanation that is not a regression:

- **1 was my own conformance test**, caught mid-edit: the suite was
  running while I was changing the waiver file, so for a few minutes a
  row was both registered and waived. It passes now. Lesson: a suite run
  concurrently with edits produces a diff you cannot trust.
- **1 academy test** that passes on a rerun.
- **5 in test_data_consistency.py**, which I never touched -- `git log`
  over that file across tonight's commits is empty. They are integration
  tests that skip unless MONGO_URL and DB_NAME are set, and they load
  those from `backend/.env`. **A git worktree does not get a gitignored
  .env**, so at the baseline they SKIPPED and at HEAD they RAN and
  failed against a server that is not up. The comparison was measuring
  the worktree, not the code.

So: **no failure in the 9,521 was introduced tonight.** The detector
tests all pass, including 13 conformance tests.

The worktree-versus-.env trap is worth remembering: comparing a branch
against a worktree silently compares two different environments
wherever a gitignored file matters.

---

---

## 5a. The board was reporting a number nobody recomputed

Mohit opened the live board and it still said **"351 no algorithm
yet"**. That figure was hand-written, and it had been wrong for a day:
147 rows were registered and running behind it.

The fix is not a new number, it is removing the chance to type one.
`backend/scripts/build_detector_board.py` now derives every status on
that page from the live registry and the waiver file: a registered row
gets its authorisation grade from `detector_quality`, its scope, its
`quality_id`, its declared needs and the module its algorithm actually
lives in; an unregistered row gets its waiver bucket and that waiver's
own reason. Only the prose -- the catalogue's clauses and my reading of
each row -- is carried across, because that is not derivable.

A conformance test (now 14) regenerates the board and fails if the
committed file has drifted from the registry. I corrupted one row's
status to `NOT BUILT` -- the exact stale value that caused this -- and
confirmed the test fails on it before restoring the file.

### And rebuilding it found six detectors that may speak without evidence

Eight rows are cleared to CAPTION. **Two bought it with a
measurement**: mate in one and mate in two, against Lichess labels with
a negative control. **The other six did not.** Open-file control
(CG-11-08), seventh-rank occupation (CG-11-10), pawn break timing
(CG-12-11), opposition (CG-14-01), knight outposts (CG-14-29) and king
centralization (CG-14-36) carry a caption grade from the hand-written
table in `detector_quality`, written before the evidence bar existed,
with no recall and no false-positive rate on record anywhere.

The gate is working exactly as designed -- a human decision beats an
automatic promotion, deliberately. But six positional concept detectors
can speak to a player today on a decision nobody can now audit, and
positional concepts are where a wrong caption costs most. The board
asks whether to demote them to shadow until each is measured; I would.

## 6. What I would not claim

- **That 523 are done.** 147 are. At this rate the remainder is days.
- **That the behavioural half works.** One detector detected one planted
  fault and also fired on a player without it. 37 of 39 have no power at
  800 moves per player.
- **That the mate shapes are accurate enough to show a player.** Recall
  is measured; the false-positive rate is not, so they stay shadow.
- **That anything is live.** Nothing is deployed, by your ruling.

## 7. What I would do next, in order

1. **A materiality gate** for the three rows firing on 20-38% of
   decisions. A detector that fires on everything teaches nothing.
2. **Negative controls** for the nine mate shapes, which is the only
   thing standing between them and a caption grade.
3. **Finish the difficulty primitive and wire it into CG-01-09**, since
   the review just demonstrated its confound experimentally.
4. **Power** for the behavioural rows: either far more games per player,
   or detectors whose slices are not this thin.
5. Keep adapting. The code already written is still the cheapest
   coverage available, and the inventory is not exhausted.
