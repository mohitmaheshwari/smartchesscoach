# Detector-to-Coaching Mapping Catalogue

`detector_coaching_map.csv` has one row per canonical detector (523 rows; none removed). It is built by `build_detector_coaching_map.py`, so the mechanical columns do not drift.

**Fires are as of move_observations schema 27.** They come from the cohort copy pulled 15 Dec 2026: 11 students, 40 games each, with S08 left out (S08 is S01's second account). The v27 to v28 change alters detector output on about 2,420 rows (Game Review drift check), so the fire counts are a snapshot.

## Cell convention

Each cell is one of four kinds:

- **Evidence:** cites a file, a collection and field, a lesson or idea id, or a count.
- **`AUTHORED:`** coaching judgement written by hand. Causes are things the coach checks, never labels shown to a student.
- **`PROPOSED:`** content that does not exist yet.
- **`NONE`**

"Existing content" lists only what a student can reach. Anything behind a switch, unregistered or not authorised is marked `PARTLY:` with the reason.

## Files

| File | What it is | Source of truth? |
|---|---|---|
| `build_detector_coaching_map.py` | the builder | yes (logic, and the authored rule for which fires count as a student's miss) |
| `detector_coaching_authored.csv` | hand-written cells and authored detector → curriculum links | yes |
| `detector_coaching_fires.json` | cohort fire counts per detector and per S-id, cached so the map rebuilds without student data | cache |
| `detector_coaching_lichess_themes.json` | Lichess puzzle count per theme and rating band (public CC0 file) | cache |
| `detector_coaching_map.csv` | the output | generated |

## Rebuild

From the repo root:

```
python docs/detector_programme/build_detector_coaching_map.py
```

This uses the caches. To refresh them:

- add `--cohort DIR --evals FILE` for the fires
- add `--lichess FILE.csv.zst --pylib DIR` for the theme counts

## What some columns mean

- **status:** `exists` means the finding reaches a student by some path AND a curriculum idea teaches it. `partly` means one of the two is missing. `proposed` means the detector is not registered and there is no curriculum idea.
- **Two ways to reach a student.** A row can reach a student in two ways, and they are separate columns:
  - `bus_reaches_player`: the new detector bus speaks for this id through `detector_bus_moments.bus_claim`. This is the board's `reaches_player`; 7 rows today, all mates.
  - `older_path_authorised`: an older detector (a gap, caption or concept detector, listed in `detector_reconciliation.csv`) covers the same idea. It had a caller on 30 Nov, and `detector_quality.is_authorized` allows it today at caption or plan grade.
  - CG-20-01 is an example: `bus_reaches_player` = no, but `gap:piece_safety:simple_hang` and `tactic:free_piece_exact` reach the student, so its status is `exists`.
- **event_group:** authored. Rows that see the same event from different sides share one group: one problem for the coach, not several names for it. `REPORT.md` ranks missing content by group. Rows not seen on the cohort carry their catalogue category instead.
- **board_check:** over every costly-miss fire, the share where the claim holds on the board. It is checked with python-chess, and exchanges are counted by a swap routine. The column also says whether the rule is independent of the detector. The facet rows (CG-05) reuse the detector's own function, so for them the engine check is the independent part.
- **cohort_example:** each example passed the board rule and a local Stockfish check: the stored best move beats the played move by at least 100 cp at depth 14. Every checked candidate, pass or fail, is logged.
- **A costly miss:** the move lost at least 100 cp, and the detector's payload says the student missed, allowed or left something.
- **Per-student MDE:** the smallest difference in per-move rate between one student and the rest that could be detected. It uses a two-sided 0.05 test with a Bonferroni correction over 11 students (z 2.84) at 80% power.
- **"Above bar":** a student whose rate is above the rest at z 2.84 or more. This is a rate per move, so it mixes in the student's general error rate. Read the row's diagnostic method before calling it a finding.
- **CG-13-16 counts, compared with Game Review's 945 / 76:** Game Review counts every CG-13-16 fire at 100 cp or more for all 12 cohort students, whether the threat was answered or not: 945. The map keeps only fires where `still_there` is true (the costly-miss rule) and leaves out S08: 525. With S08 put back it is 558. The threat-gone subset is 76 with S08 and 74 without. Same schema 27 rows; log `step6_cg1316_counts.log` in the task folder. The detector itself has a defect: detector_catalogue.py:552-569 sets `still_there` from any winning capture, not the same threat. The fix is pending on Game Review's branch.
- **prevention_power:** how many games before and after teaching are needed to see the median student's costly-miss rate halve.
