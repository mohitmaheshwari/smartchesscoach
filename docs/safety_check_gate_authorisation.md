# Measured authorisation: the counting rule behind the safety check lesson

Status: **measurement for review. No product code. Nothing is promoted by this file.**
Goes with: [safety_check_lesson_scope.md](safety_check_lesson_scope.md), open question 3.
Data: the local cohort copy (11 students, S08 left out, move_observations schema 27) and the public Lichess puzzle file. No live reads, no model calls.
Logs: `chessguru_tasks/DETECTOR_COACHING_MAP/scope3_*.log`, `scope4_engine_rule_probe.log`, `scope5_engine_rule_lichess2.log`.

## Update, 28 Dec: way (b) chosen; the rule now counts only NEW losses

The reviewer accepted the refusal of the detector rule and chose way (b). Sections 1 to 6 below are the 27 Dec record and are left as they were. Their engine-rule numbers (blunder check 60% of costly moves, 2.8 per game) are **superseded** by this section.

**What changed in the rule (v3).** A loss counts only if the student's move made it possible. Every win is measured from the position before the student's move, so an even trade never counts. The blunder check counts a costly move (fresh drop ≥ 100) when any of these holds:

- a capture that was **not already winning** with the student passing (null-move position) now wins ≥ 1 pawn;
- the opponent's best line wins ≥ 1 pawn more than it would have after a pass;
- the opponent now mates, and a pass would not have allowed mate;
- the move answered the old threat (its first move no longer wins or mates), and the opponent's best line now wins ≥ 1 pawn or mates. That is a new loss in place of the old one.

Loose pieces count when a capture that was not already winning now wins ≥ 1 pawn.

The engine's memory is cleared before each move, so a label is the same every run. Code: `scratchpad/dcm/engine_rule_v2.py`, not in git.

**Why each step was taken** (logs in the task folder):

- **v2** added the null-move check. Reading six dropped Lichess cases (`scope6_v2_drop_handread.log`):
  - Five were threats that already stood before the move. That is correct under the new definition: they are "threat not answered", not blunder checks.
  - One was a bug. gxh4 removes the old threat (the rook) but opens a new mate, and v2 compared mate with mate by size only. v3 fixes it.
- **Reproducibility.** Without clearing the engine's memory, 43 of 200 packet labels (21.5%) differed from a cleared run (`scope7_stability.log`). With clearing, two runs agree on 200 of 200.
  - So the rule is now reproducible. But many labels sit close to the one-pawn line, and a different depth would move some of them.
  - The blind labels grade the reproducible version.

**Results, reproducible v3** (`scope8_rule_v3_repro_students.log`, `scope8_rule_v3_repro_lichess.log`):

| Check | Blunder check | Loose pieces |
|---|---|---|
| Lichess, costly setting-up move with **no threat before it**, so the loss must be new (outside label) | 87/92 = 94.6% (87.9-97.7), depth 20 | 59/64 = 92.2% (83.0-96.6), on hangingPiece puzzles, depth 20 |
| Lichess, all costly setting-up moves | 195/288 = 67.7% | 117/185 = 63.2% (hangingPiece) |
| Quiet student moves counted (n=200) | 2/200 = 1.0% (0.3-3.6) | 2/200 = 1.0% (0.3-3.6) |
| Per student, last 10 games, per game | median 2.2 (0.9-3.6) | median 1.1 (0.4-1.7) |
| Share of fresh-costly moves | median 51% (22-65%) | — |
| Students at or above the cut-off | 10 of 11 at 1.0 | 10 of 11 at 0.5 |
| Power, 10 games (Poisson 95%) | clearly above 9, cannot tell 2 | clearly above 6, cannot tell 5 |

The all-puzzles line is not a recall figure. Most Lichess setting-up blunders (196 of 288) leave a threat that already stood, and by this definition those are not new.

The hangingPiece draw is n = 200 as asked, but only 64 of its costly items had no threat before the move. A clean n ≥ 200 for loose pieces needs a draw of about 600.

**Sanity on the four hand-read moves:**

| Move | Label | Why |
|---|---|---|
| S03 Be8 | not counted | the opponent had no strong answer; correct |
| S09 Bd5 | counted, blunder check and loose | Nxd5 is a new capture; correct |
| S04 d6 | counted, blunder check | the move adds two pawns of loss on top of the old Bxf1 threat; borderline |
| S01 h4 | counted | borderline: in the pass position, the engine scores the old Rxd3 just under one pawn, so the d3 pawn is not treated as already lost. The coordinator's concern about this exact case is not settled by the engine. The blind labels decide it. |

**The blind test, status: packet built, not yet labelled.**

- `chessguru_tasks/DETECTOR_COACHING_MAP/blind_packet/` holds `packet.json` (206 items) and `INSTRUCTIONS.md`.
  - 200 cohort costly moves: 100 the rule counted and 100 it did not (by the run that built the packet; the reproducible labels give 107 and 93).
  - 6 controls: 3 Lichess one-move hanging pieces, 3 quiet moves after which the opponent has no capture.
  - No rule output, no S-ids.
- The answer key and the reproducible rule labels are in `work/`, which the labeller is told not to open.
- The labeller reads the board with python-chess only: no engine, no paid model calls. It answers one forced question per item and must give a line for every "yes". `grade_blind.py` replays each line with plain python-chess and checks the material against the position before the move. Controls are graded first.
- **One difference from the 3 Dec judge method:** that method used two separate paid calls per item. Here a window labels in its own session in one pass, so the free answer and the forced answer are not kept apart.
- **Needs:** a fresh window, assigned by the coordinator. I do not start helper agents.

## Update 2, 28 Dec: blind board labels and item 4

Logs, all in the task folder:

- `scope9_grade_all.log`, `scope9_grade_no_incheck.log`, `scope9_controls_handread.log`
- `scope10_handread_verdicts.md`, `scope10_handread_disagreements.log`
- `scope11_item4_breakdown.log`, `scope11_handread_agreed.log`, `scope11_item4_estimates.log`

### Controls

- **First control set: void.** The labeller answered 3 of 6 as expected. The 3 misses were the "yes" controls, and the labeller was right on each. I had picked them from Lichess hangingPiece puzzles without the new-loss check, and in all three the loss already stood before the move (P010 and P092: mate already on the board; P022: in check with one legal move).
- **Second control set: passed 6 of 6** (`blind_controls2`, key `work/controls2_key.json`, graded by the coordinator).
  - 4 verified "yes": the replies named were Kxg5, Qxb6, Bxh2 and Bxe2, the same as the key.
  - 2 verified "no".
  - The labeller is valid.

### Blind labels against rule v3

206 items, all answered, 0 unsure. 31 "yes" passed the line gate; 3 failed it.

| Half | Agreement | Without the 9 in-check items |
|---|---|---|
| counted by the rule | 25/105 = 23.8% (16.7-32.8) | 25/98 = 25.5% (17.9-35.0) |
| not counted by the rule | 86/92 = 93.5% (86.5-97.0) | 85/91 = 93.4% (86.4-96.9) |

### Hand reads (board plus depth 18-20 engine lines)

| Group | Sample | Rule right | Label right | Unclear |
|---|---|---|---|---|
| rule yes, label no | 20 of 80 (seed 31) | 5 | 13 | 2 |
| label yes, rule no | all 7 (including P147) | 7 | 0 | 0 |
| both yes | 10 of 27 (seed 37) | 10 (true new losses) | | |

- In the label-yes / rule-no group, each claimed capture loses for the side that plays it.
- In P164 and P170 the real win is a bigger fork than the labeller named.
- Where the labeller is wrong, it misses quiet traps, check-then-capture, forced mates by checks, and a piece lost one move later. Where the rule is wrong, see D1-D6 below.

### Item 4 (1): corrected precision of rule v3

Combining the strata (27 both-yes at 10/10 true, 80 rule-yes / label-no at 5/20 rule-right), with Beta-posterior simulation, 100,000 draws:

| Unclear counted as | Precision | 95% interval |
|---|---|---|
| label right | 43.5% | 30.7-58.7 |
| rule right | 50.4% | 36.1-66.1 |

**v3 fails.** About half of what it counts is not a new loss.

The not-counted half is 93/93 right on what was checked: the 86 agreed "no" items plus the 7 hand-read label-yes items. But the 86 were not read by hand, and the labeller is weak on quiet tactics. So a loss that both the rule and the labeller missed would not show up here.

### Item 4 (2): what explains the over-count

| Cause | Items of the 80 | How measured |
|---|---|---|
| **Not worse than passing:** after the move, the position is no worse (by 1 pawn, engine score, mate-aware) than if the mover had passed. The move cost something against the best move, but did not hand over anything new. | **63** | mechanical |
| D5: negative pass loss (passing would have lost the opponent material) | 18 | mechanical |
| D3: the after-line's first capture is an old capture | 13 | mechanical |
| D2: the move gives check (an old threat becomes illegal for one move) | 9 | mechanical |
| D1: a mate score after the move or after a pass | 6 | mechanical proxy |
| D6: long-line material noise, even trades | about 16 | 4 of the 13 label-right reads, times 80/20 |
| D4: the same lost unit moves square | about 8 | 2 of the 13 label-right reads, times 80/20 |

- The classes overlap. All but D4 and D6 sit mostly inside "not worse than passing".
- The other 17 of the 80: 10 are worse than passing, and 7 had the mover in check, where no pass position exists.
- D1 includes P092, a new capture that only works because an old mate forces the reply.

### Item 4 (3): the v4 plan

Research scripts only; no product code.

**Blunder check v4 counts a costly move (fresh drop ≥ 100) when either holds:**

- **W:** the engine scores the position after the move at least 100 cp worse for the mover than after a pass (mate-aware scores). This replaces v3's clause on new captures and its clause comparing material lines. It fixes D1 (mate in the scores), D4, D5 and D6.
- **E′, "a new loss in place of an old one":** the move truly answered the old threat. That means not by giving check (fixes D2): the old threat's first move no longer wins or mates. And the opponent's best line wins ≥ 1 pawn net of what the move captured, or mates. And that line's first capture is not an old capture (fixes D3).

**When the mover is in check** (no pass position), v3's material clause stays.

**Loose pieces v4:** W or E′, and the first opponent capture in the line is new and nets ≥ 1 pawn.

**Paper estimate on the same 206 items** (development only, optimistic, not a validation):

- v4 counts 56 of 200 cohort items (v3: 107).
- Estimated precision 69% (49-88) with unclear as label right, or 83% (63-96) with unclear as rule right.
- Of the 20 hand-read rule-yes / label-no items, v4 keeps 7: 4 rule-right, 2 unclear, and 1 label-right (P013, through E′).
- It keeps all 10 hand-read both-yes items.

**Known costs:**

- v4 drops 8 of the 27 both-yes items. Some are probably true one-pawn losses where the eval does not move a full pawn (P202-like). These 8 are read by hand before anything else.
- It also drops P153, a checking piece lost a move later while an old threat stood.
- It adds 7 items v3 did not count. Their truth is unknown until read.

**Checks before a new blind test:**

1. Two runs give identical labels (engine memory cleared per move).
2. Lichess recall on costly blunders with no threat before them, at depth 20: at or near v3's 94.6%.
3. Quiet-move control ≤ 2%.
4. Hand reads of the 8 dropped both-yes items and the 7 newly added.

**Then a fresh blind sample:**

- New cohort costly moves, none of the 206: 100 v4-counted and 100 v4-not-counted.
- 6 new verified controls, made the same way as controls2, and read by me on the board.
- A fresh window labels it, board only.
- Grade both halves, then hand-read the disagreements.

The W threshold (100 cp) is the one-pawn convention used throughout; it is not tuned here.

## Verdict (27 Dec, kept as the record)

1. **The combined detector rule is refused for Plan.**
   - The rule: a costly move counts in a habit group when a detector of that group fires with miss polarity and passes the board check.
   - Against a fresh engine, precision is 33% to 72% and recall is 22% to 60%.
   - Hand reads show why: the detectors call a capture "free" when it is not, and they call a missed chance of the student's own "a reply that refutes the move".
2. **The scope's evidence number must be restated.** "51% to 71% of costly moves sit in the habit groups" was counted with the refused rule. Counted with the engine-material rule below, the share is 39% to 85% (median 70%). The conclusion stands, and for most students it is stronger.
3. **Proposed instead: the engine-material rule.** It uses a fresh Stockfish search plus material counted along engine lines, with no detector inside. Measured against outside labels (Lichess):
   - Lichess blunders counted: 92.0% at depth 20 (88.4-94.6). Of those our search calls costly, 95.8%.
   - False positives on quiet student moves: 1.5%.
   - A clean hard negative control could not be built from Lichess (section 4).

   As the bar is written, that is short of Caption: recall is under 95% and there is no clean hard negative. The two ways to close it are in section 6.

## 1. The rule that was tested

For each stored-costly student move (cp_loss ≥ 100), the move counts in group G when any detector mapped to G (`detector_coaching_authored.csv`) fires with miss polarity (`is_negative`) and passes `board_check` (`build_detector_coaching_map.py`).

| Group | Detectors | Counted moves (40 games each) |
|---|---|---|
| blunder check | CG-20-08, CG-20-09, CG-20-10 and the rest of that event group | 1,029 |
| threats | CG-13-16, CG-07-02, CG-05-10 and the rest | 436 |
| loose pieces | CG-20-01, CG-20-02, CG-05-03, CG-05-11 and the rest | 361 |
| captures | CG-07-07, CG-20-03 and the rest | 416 |

Total stored-costly moves: 2,324.

## 2. The independent truth

The truth uses a fresh Stockfish search at depth 16, not the stored analysis. Material is counted along the engine's own lines (the last quiet point within 12 plies), not with the swap-count routine the board check uses.

| Group | True when |
|---|---|
| blunder check | the fresh drop is ≥ 100, and the opponent's best line wins ≥ 1 pawn of material, or mates, or some opponent capture wins ≥ 1 pawn |
| loose pieces | the fresh drop is ≥ 100 and some opponent capture wins ≥ 1 pawn of material |
| threats | the fresh drop is ≥ 100; before the move, a pass would have lost ≥ 1 pawn on square X; and a capture on X still wins ≥ 1 pawn after the move |
| captures | the fresh drop is ≥ 100; the student's best capture would have won ≥ 1 pawn; and the move played was not such a capture |

The truth was loosened twice before the final run, each time after reading failures (runs 1 and 2 are kept in the logs):

- Run 1 counted material only to the first quiet point, so it missed tactics that pay off later.
- Run 2 asked whether the engine's best line takes the piece. A hanging piece is still hanging when the opponent has a mate instead.

The final numbers are run 3, the most generous to the rule.

## 3. Results for the combined rule (run 3, seed 7)

**Precision**: 200 counted moves per group, sampled at random.

| Group | Confirmed | 95% CI | Main failure |
|---|---|---|---|
| blunder check | 133/200 = 66.5% | 59.7-72.7 | 61: the engine line wins no material (the loss is a missed chance or positional) |
| threats | 65/200 = 32.5% | 26.4-39.3 | 86: no threat stood before the move, or it no longer wins after it |
| loose pieces | 144/200 = 72.0% | 65.4-77.8 | 25: the engine line wins no material |
| captures | 89/200 = 44.5% | 37.8-51.4 | 88: no capture actually wins material |

**Recall and negative control**: 300 stored-costly moves, sampled at random.

| Group | Truth positive | Recall | Truth negative | Counted anyway |
|---|---|---|---|---|
| blunder check | 155 | 60.0% (52.1-67.4) | 145 | 30.3% (23.4-38.3) |
| threats | 27 | 51.9% (34.0-69.3) | 273 | 14.7% (10.9-19.3) |
| loose pieces | 99 | 22.2% (15.2-31.4) | 201 | 5.5% (3.1-9.5) |
| captures | 39 | 43.6% (29.3-59.0) | 261 | 13.8% (10.1-18.5) |

**False-positive sample, read by hand on the board** (depth 18, three lines each; `scope3_fp_handread.log`):

- **S04 move 30 d6, counted as "missed free capture" Qxg5.** Not free. The student's rook on f1 was hanging, and Qxg5 Bxf1 loses the exchange. The rule is wrong; the real miss was not saving the rook.
- **S09 move 21 Bd5, counted as "missed free capture" dxe3.** Not free. The pawn on d4 blocks the rook's attack on d7, so dxe3 Rxd7 loses the queen. The rule is wrong.
- **S03 move 45 Be8, counted as a blunder check (CG-20-09).** After Be8 the opponent has nothing; the best replies hold the balance. The loss is Rxf6+ not played, which is the student's own missed chance. The rule is wrong.
- **S01 move 28 h4, counted as a loose pawn (CG-20-02).** Borderline. The pawn does fall later (…Kxh4), but the d3 pawn was already lost before the move. My truth scored it not loose; a coach could say either.

Three of four hand reads side with the engine. The detector defects behind them:

- CG-07-07 / CG-20-03 count a capture as free without asking what it costs elsewhere: an own piece left hanging, or a line opened onto the queen.
- CG-20-09 fires on any costly move with no single refuting capture, including the student's own missed chances.
- CG-13-16 is the known `still_there` defect (detector_catalogue.py:552-569).

**Stored versus fresh**: 254 of 300 stored-costly moves (85%) are also costly by the fresh depth-16 search. The 15% gap is a property of the stored analysis or of depth, and it is not settled here.

## 4. The engine-material rule as the counter

It is the same definition as the truth in section 2, used as the rule itself.

**Per student, last 10 games** (`scope4_engine_rule_probe.log`; 584 stored-costly moves):

| Student | Fresh costly | Blunder check | Loose | Threats | Captures | Any group, share |
|---|---|---|---|---|---|---|
| S01 | 42 | 24 | 10 | 6 | 5 | 60% |
| S02 | 47 | 28 | 20 | 6 | 9 | 70% |
| S03 | 79 | 41 | 24 | 8 | 22 | 71% |
| S04 | 52 | 41 | 26 | 11 | 4 | 85% |
| S05 | 36 | 22 | 14 | 1 | 6 | 69% |
| S06 | 44 | 31 | 15 | 5 | 6 | 77% |
| S07 | 44 | 26 | 17 | 8 | 6 | 61% |
| S09 | 46 | 30 | 17 | 9 | 7 | 78% |
| S10 | 47 | 33 | 19 | 5 | 8 | 74% |
| S11 | 45 | 27 | 9 | 4 | 4 | 62% |
| S12 | 38 | 13 | 6 | 1 | 6 | 39% |

Per game (median, range):

| Group | Median | Range |
|---|---|---|
| blunder check | 2.8 | 1.3-4.1 |
| loose pieces | 1.7 | 0.6-2.6 |
| threats | 0.6 | 0.1-1.1 |
| captures | 0.6 | 0.4-2.2 |

The blunder check is 60% of fresh-costly moves at the median (34-79%).

Students who pass each candidate cut-off (per game, last 10 games):

| Group | 0.3 | 0.5 | 1.0 | 1.5 | 2.0 |
|---|---|---|---|---|---|
| blunder check | 11 | 11 | 11 | 10 | 10 |
| loose pieces | 11 | 11 | 9 | 7 | 3 |
| threats | 9 | 8 | 1 | 0 | 0 |
| captures | 11 | 9 | 1 | 1 | 1 |

**Outside labels: Lichess puzzles.** Each puzzle starts right after a blunder that its solution punishes. 300 puzzles, taken every 3,000th row, then sampled with seed 11.

| Check | Result |
|---|---|
| The setting-up blunder is costly, depth 16 | 287/300 = 95.7% (92.7-97.5) |
| Counted as blunder check, depth 16 | 274/300 = 91.3% (87.6-94.0); of the 287 costly, 274 = 95.5% |
| The setting-up blunder is costly, depth 20 | 288/300 = 96.0% (93.1-97.7) |
| Counted as blunder check, depth 20 | 276/300 = 92.0% (88.4-94.6); of the 288 costly, 276 = 95.8% |
| Counted as loose on hangingPiece puzzles | 11/12 (too few to grade) |

**Hard negative control** (outside labels): in each puzzle position, the solver plays the best move that is not the solution. That is a costly miss of the student's own chance, not a move the opponent can punish, so the blunder check should not count it.

- Result: 129 of 299 counted (43.1%).
- **This set is not clean, so the 43% is not a false-positive rate.** Of the 121 counted cases in the re-run, 75 had the solver's material already under attack before the move. Moving something else really did let the opponent win material.
- Hand reads (`scope5_hardneg_handread.log`): in one, the alternative Ke2 allows a run of checks that wins the b2 pawn. In another, Rc6 ignores a promotion threat. Both are true "their answer wins material" cases.
- A puzzle's best non-solution move is often also a blunder of its own, so this way of building a negative fails.
- A clean hard negative needs positions that are labelled one by one: costly, and no reply wins material. The S03 Be8 case in section 3 is one; the engine rule correctly does not count it.

**Easy negative control**: 200 quiet student moves (stored cp_loss < 30).

| Group | Counted anyway |
|---|---|
| blunder check | 3/200 = 1.5% (0.5-4.3) |
| loose pieces | 3/200 = 1.5% (0.5-4.3) |
| threats | 0/200 |
| captures | 0/200 |

## 5. Against the bar

**The bar.** `detector_evidence` grades Caption at recall ≥ 95% on n ≥ 200 and false positives ≤ 5% on a control of n ≥ 100. The one Plan-grade habit (`destination_safety_exact`) passed 200/200 reviewed fires, with 82.5% recall.

| Rule | Recall | False positives | Reading |
|---|---|---|---|
| Combined detector rule | 22-60% | 5.5-30% | Fails on every group. Refused. |
| Engine-material rule, blunder check | 92.0% at depth 20 on Lichess n=300 (95.8% of those it calls costly) | 1.5% on quiet moves n=200; no clean hard control | Short of Caption as written. The recall gap is the 12 puzzles our depth-20 search does not call costly at all. |
| Engine-material rule, loose / threats / captures | not measured | not measured | No outside label set big enough yet. Lichess hangingPiece gave 12 puzzles in this sample; a themed draw is needed. Not promoted here. |

**Power, per student, last 10 games** (Poisson 95% interval against the cut-off):

Measured with the engine-material rule counts in section 4:

| Habit, cut-off | Clearly above | Clearly below | Cannot tell |
|---|---|---|---|
| blunder check, 1.0 per game | 10 | 0 | 1 |
| loose pieces, 0.5 | 8 | 0 | 3 |
| loose pieces, 1.0 | 4 | 0 | 7 |
| threats, 0.5 | 1 | 0 | 10 |
| captures, 0.5 | 1 | 0 | 10 |

- Ten games are enough to open the blunder check, and nearly enough for loose pieces at 0.5.
- For threats and captures, 10 games cannot separate a student from the cut-off. Those two need more games, or they stay closed in V1.

## 6. What the reviewer is asked to decide

1. Accept the refusal of the combined detector rule for this use. The detectors stay as they are; their defects are listed in section 3 for whoever owns them.
2. For the blunder check, pick one way to close the gap:
   - (a) Accept recall measured on the moves the rule calls costly (95.8%). The lesson counts only costly moves, and the 12 missed puzzles are positions our search does not call costly at all.
   - (b) First build a clean hard negative: about 100 costly positions where no reply wins material, labelled on the board by a blind second Claude (the 25 Dec board-ruling rule), then grade.

   Until one of these is done, the rule stays Shadow.
3. For loose pieces, threats and captures: run a themed Lichess draw (hangingPiece, and the threat and capture themes the map lists) at n ≥ 200 before any of them may open a lesson on its own.
4. The scope's section 0 and section 6 numbers are restated from section 4 here.
