# Where this came from, and what it is not

Supplied by Mohit on 2026-12-02 as
`ChessGuru_Active_Diagnostic_Implementation_Pack.zip`, produced outside
this repository from the three briefs in `docs/detector_programme/`
(`waived_rows_*.md`). Those briefs round-tripped byte-identical, checked
by md5 on extraction.

**It is a proposed implementation direction, not certified work.** Its
own VERIFICATION.txt says so: "Actual repository, code, items, and
thresholds tested: no" and "No implementation, engine run, dataset
measurement, deployment or independent coach review performed." The
repository catalogue remains the authority on what a row means.

## Reconciled against the live registry, 2026-12-02

All 308 of its row headings matched the live waiver file exactly: none
missing, none already registered, none absent from the catalogue. Its
Batch 1 and Batch 2 target IDs were checked individually and all ten are
real, waived, and in the bucket the plan assumes.

## Claims it makes about this repo, checked

- **"`multipv` as a list of scores is insufficient to classify candidate
  moves; extend adapter to attach move identities."** WRONG, and our
  fault: the body has always appended `(cp, move)`. The published type
  annotation said `List[float]`, our brief quoted that annotation, and
  the pack reasoned correctly from a false statement. Annotation fixed.
- **"Replace outcome-derived production `is_critical`."** CORRECT.
  `is_critical` is set by `cp_loss >= 100 or evaluation in (blunder,
  mistake)`, recorded at `services/move_observation_deriver.py:836`
  where it was measured true on 11,984 of 11,984 fires.
- **"Do not add a nonexistent game runner."** CORRECT, and already the
  approach taken for the twelve EPISODE rows.
- **Tablebase provisioning.** Not verified from here. A committed
  endgame snapshot does exist
  (`data/corpus_snapshots/curriculum_endgame_tablebase_2026-08-29.json`,
  127 KB), which is not the same thing as a Syzygy install and may serve
  some of the 28 rows without one. Whether the server has Syzygy files
  is an unchecked claim carried from a memory note of 2026-11-27.

## The objection the pack does not address

Every ASSESSMENT, EXPERIMENT and LONGITUDINAL row needs a human to sit
down and answer something. Measured delivery on this product is close to
zero: 2,385 Lichess imports against 4 same-day review opens by 3 users
in 14 days, and 20,781 in-app notifications of which none was ever read
(both verified 2026-11-25, not re-checked since). The plan therefore
moves the evidence base of the programme onto the one mechanism here
that has never worked. GAME-mode rows are ordered first for that reason,
and one exercise should be proved deliverable to one real person before
item banks are authored.
