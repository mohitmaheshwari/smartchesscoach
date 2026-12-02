# Where this came from, and what it is not

## Integrity re-checked 2026-12-02 (later the same day)

Mohit pointed at the zip again and asked what about it. All 11 files were
re-extracted and compared: **every one byte-identical by md5** to the
committed copy, and all 12 paths (the 11 plus this file) tracked in git.
`...Pack (1).zip` in his Downloads is a plain re-download, identical md5
to the original.

## READ THE prior_resolution FOLDER. I had not.

Also found on re-checking: of the 11 files I had only ever read two, the
308-row spec and the master prompt. The whole `prior_resolution/` folder,
413 KB, had gone unopened, and it already contained two things I spent
real time on 2026-12-02 deriving by hand:

* a **`feasibility`** column per row, and
* a **`lichess_theme`** column per row,

in `182_ROW_IMPLEMENTATION_MATRIX.csv`. The morning was spent censusing
lichess themes against the catalogue and reasoning out which rows were
cheapest, both of which were sitting in a committed file. Open the whole
handoff before planning around part of it.

### The 26-row buildable set

Computed from the matrix on 2026-12-02, and it reproduces the figure
`prior_resolution/VERIFICATION.txt` states independently: **26 of the 182
rows depend only on providers this repo already has** (Q, TACT, TH,
MATE). 24 Group A and 2 Group B; 24 move scope and 2 move+player; 23 of
the 26 name a lichess theme. The other 88 Group A rows each need at least
one provider that does not exist.

CG-05-02 of those is built, so **25 remain, and they are the cheapest
work in the programme.** Among them CG-09-03 and CG-09-04 (mate in three,
mate in four or more) are the two independently identified that morning
as nothing more than a depth argument to `forced_mate_in`.

Spot-checked rather than trusted, since the matrix calls itself "a
proposed dependency classification, not a repo audit":
`services/attraction_puzzle_proof.py` and
`services/interference_puzzle_proof.py` both exist, and all six rows
sampled (CG-08-14, CG-08-16, CG-09-03, CG-09-04, CG-13-17, CG-16-01) are
still WAIVED in the live board. Deflection and decoy have no dedicated
prover file, so the classification is good but not perfect.

### The sobering column

Only **34 of the 182** rows name any lichess theme at all, and most of
those are qualified "(proxy)", "(overlap)" or "(sampling only)". All 68
Group B rows say "none (no exact external theme for construct)". So
**148 of 182 cannot be validated against an outside label set** and need
the precision-with-adjudication route instead, with recall stated as
unknown. That is a far sharper version of what was measured by hand that
morning (middlegame-positional and opening rows have no themes).

---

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
