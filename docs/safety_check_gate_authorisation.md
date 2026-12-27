# Measured authorisation: the counting rule behind the safety check lesson

Status: **measurement for review. No product code. Nothing is promoted by this file.**
Goes with: [safety_check_lesson_scope.md](safety_check_lesson_scope.md), open question 3.
Data: the local cohort copy (11 students, S08 left out, move_observations schema 27) and the public Lichess puzzle file. No live reads, no model calls.
Logs: `chessguru_tasks/DETECTOR_COACHING_MAP/scope3_*.log`, `scope4_engine_rule_probe.log`, `scope5_engine_rule_lichess2.log`.

## Verdict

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
