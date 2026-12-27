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

- **A costly miss:** the move lost at least 100 cp, and the detector's payload says the student missed, allowed or left something.
- **Per-student MDE:** the smallest difference in per-move rate between one student and the rest that could be detected. It uses a two-sided 0.05 test with a Bonferroni correction over 11 students (z 2.84) at 80% power.
- **"Above bar":** a student whose rate is above the rest at z 2.84 or more. This is a rate per move, so it mixes in the student's general error rate. Read the row's diagnostic method before calling it a finding.
- **prevention_power:** how many games before and after teaching are needed to see the median student's costly-miss rate halve.
